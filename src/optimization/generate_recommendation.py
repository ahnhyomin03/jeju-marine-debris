"""
최종 추천 모델 — 위험도 스코어링(4개 zone) + OR-Tools VRP 모듈을 연결해서
"이번 주/이번 달에 어느 구간을, 며칠에 걸쳐, 몇 명 투입해서, 얼마의 비용으로
수거하면 좋은지"를 출력하는 스크립트. run_optimization.py의 기존 로직
(zone-restricted 차량 제약, 다중 라운드, 민감도 분석)은 그대로 재사용하고,
그 위에 "실측 인건비 단가"와 "실측/추정 구분 라벨"만 얹는다.

⚠️ **4개 zone(김녕리·사계리·차귀도·위미) 중 완전 실측은 한경면(=차귀도 zone) 1곳뿐이다.**
김녕리(=구좌읍)는 제주시 제공 CSV로 인력 규모·톤수만 실측 반영됐고 비용단가는 한경면과
공유하는 가정이다(하이브리드). 나머지 2개 zone(사계리·위미)은 정보공개포털 "정보목록 건수"를
활동량 proxy로 삼아 인력 규모를 추정한 값이며, 이 사실은 아래 모든 출력물(CSV/지도/리포트)에
명시된다.

실행: python -m src.optimization.generate_recommendation
(venv 필요 - README_optimization.md의 "실행 방법" 절 참고)

출력:
  - data/processed/optimization/recommended_schedule.csv  (주간/월간 추천 수거 스케줄)
  - docs/images/recommended_schedule_map.html              (지도 시각화)
  - docs/recommendation_summary.md                          (요약 리포트)
"""

import sys
import os
import json
import datetime
from pathlib import Path

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.optimization.config import (  # noqa: E402
    CONFIG,
    ZONE_DATA_CONFIDENCE,
    ZONE_PERSONNEL_ESTIMATE,
    ZONE_TO_MYEON,
    ZONE_INFO_LIST_COUNT,
    HANGYEONG_ACTUAL_2025,
    HANGYEONG_ANNUAL_TOTAL_WON,
    HANGYEONG_DAILY_WAGE_WON,
    HANGYEONG_TOTAL_PERSONNEL,
    describe_data_confidence,
)
from src.optimization.data_loader import (  # noqa: E402
    load_segments_or_dummy,
    filter_priority_zones,
    add_estimated_demand,
)
from src.optimization.route_optimizer import build_nodes, solve_vrp  # noqa: E402
from src.optimization.baseline import (  # noqa: E402
    compute_pure_routing_savings,
    compute_combined_filtering_and_routing_savings,
    compare_priority_reallocation,
    split_reallocation_savings_by_confidence,
)
from src.optimization.visualize import plot_routes_folium  # noqa: E402
from src.optimization.run_optimization import (  # noqa: E402
    run_multi_round,
    MAX_ROUNDS,
    TIME_LIMIT_SEC,
    BASELINE_METHOD,
)
from src.optimization.sensitivity import _to_markdown_table  # noqa: E402
from src.optimization.jejusi_trend import summarize as summarize_jejusi_trend  # noqa: E402

OUTPUT_DIR = Path("data/processed/optimization")
MAP_OUTPUT = Path("docs/images/recommended_schedule_map.html")
SUMMARY_MD = Path("docs/recommendation_summary.md")
SCHEDULE_CSV = OUTPUT_DIR / "recommended_schedule.csv"
SAVINGS_JSON = OUTPUT_DIR / "savings_summary.json"

# 가정: 우선순위에서 밀린(risk_score 하위) zone은 연중 상시 인력 대신 "월 1회 점검 수거"로
# 전환한다고 본다. 실측 근거 없는 가정치 - 근거 문서가 생기면 이 상수만 바꾸면 됨.
REDUCED_VISITS_PER_YEAR = 12
REDUCED_VISIT_TIME_LIMIT_SEC = 10


def _next_business_days(n: int, start: datetime.date = None) -> list:
    """오늘(또는 start) 다음 영업일부터 주말을 건너뛰며 n개의 날짜를 반환.
    OR-Tools 라운드(=하루치 운영) 번호를 실제 달력 날짜로 매핑하는 데 사용."""
    if start is None:
        start = datetime.date.today() + datetime.timedelta(days=1)
    dates = []
    d = start
    while len(dates) < n:
        if d.weekday() < 5:
            dates.append(d)
        d += datetime.timedelta(days=1)
    return dates


def build_zone_priority_ranking(segments: pd.DataFrame) -> pd.DataFrame:
    """전체 4개 zone을 risk_score 기준으로 순위 매기고 데이터 신뢰도 라벨을 붙임."""
    zone_scores = segments.groupby("zone")["risk_score"].first().sort_values(ascending=False)
    ranking = zone_scores.reset_index()
    ranking.columns = ["zone", "risk_score"]
    ranking["priority_rank"] = range(1, len(ranking) + 1)
    ranking["confidence"] = ranking["zone"].map(ZONE_DATA_CONFIDENCE)
    return ranking


def estimate_reduced_zone_visit(
    zone: str,
    all_segments: pd.DataFrame,
    config: dict = None,
    visits_per_year: int = REDUCED_VISITS_PER_YEAR,
    time_limit_sec: int = REDUCED_VISIT_TIME_LIMIT_SEC,
) -> dict:
    """우선순위에서 밀린 zone의 '월 1회 점검 수거' 1회 방문 비용을 추정하고 연간
    비용으로 환산. 그 zone의 전체 세그먼트를 대상으로 OR-Tools를 1라운드만 돌려,
    하루 제약(max_route_duration_min) 안에서 실제로 도는 경로의 비용을 근사치로 쓴다
    (완전 커버를 요구하지 않음 - "점검 수거 하루"가 실제로 그렇게 동작하기 때문)."""
    if config is None:
        config = CONFIG
    zone_segments = all_segments[all_segments["zone"] == zone].copy()
    zone_segments = add_estimated_demand(zone_segments)
    zone_depot = {zone: config["depot_location"][zone]}
    zone_config = {**config, "depot_location": zone_depot, "num_vehicles": 1}
    nodes = build_nodes(zone_segments, zone_depot)
    result = solve_vrp(nodes, zone_config, time_limit_sec=time_limit_sec)
    per_visit_cost = result["total_cost_won"]
    return {
        "zone": zone,
        "per_visit_cost_won": per_visit_cost,
        "visits_per_year": visits_per_year,
        "annual_cost_won": per_visit_cost * visits_per_year,
        "segments_covered_per_visit": result["num_covered"],
        "segments_total": result["num_total"],
    }


def build_recommended_schedule(
    round_results: list,
    ranking: pd.DataFrame,
    reduced_visits: dict,
    config: dict,
) -> pd.DataFrame:
    """요청 스펙 컬럼: zone, 우선순위 순위, 추천 수거일, 투입인원(명), 예상 소요시간,
    예상 비용(인건비+장비비), 데이터 신뢰도(실측/추정)."""
    rank_lookup = ranking.set_index("zone")["priority_rank"].to_dict()
    conf_lookup = ranking.set_index("zone")["confidence"].to_dict()

    dates = _next_business_days(len(round_results))
    rows = []
    for round_result, date in zip(round_results, dates):
        for route in round_result["routes"]:
            if not route["vehicle_used"]:
                continue
            zone = route["depot_zone"]
            rows.append(
                {
                    "zone": zone,
                    "우선순위 순위": rank_lookup.get(zone),
                    "추천 수거일": date.isoformat(),
                    "투입인원(명)": config["workers_per_vehicle"],
                    "예상 소요시간(분)": route["time_min"],
                    "예상 비용(원, 인건비+장비비)": route["cost_won"],
                    "데이터 신뢰도(실측/추정)": conf_lookup.get(zone),
                    "라운드": round_result["round"],
                    "방문 세그먼트수": route["num_segments"],
                }
            )

    for zone, info in reduced_visits.items():
        rows.append(
            {
                "zone": zone,
                "우선순위 순위": rank_lookup.get(zone),
                "추천 수거일": f"우선순위 대상 아님 - 월 1회 점검 수거 권장(연 {info['visits_per_year']}회, 가정)",
                "투입인원(명)": config["workers_per_vehicle"],
                "예상 소요시간(분)": None,
                "예상 비용(원, 인건비+장비비)": info["per_visit_cost_won"],
                "데이터 신뢰도(실측/추정)": conf_lookup.get(zone),
                "라운드": None,
                "방문 세그먼트수": info["segments_covered_per_visit"],
            }
        )

    return pd.DataFrame(rows)


def _write_summary_md(
    ranking: pd.DataFrame,
    schedule: pd.DataFrame,
    pure_routing_cmp: dict,
    combined_cmp: dict,
    labor_cmp: dict,
    labor_split: dict,
    reduced_visits: dict,
    deprioritized_zones: list,
    num_total_segments: int,
) -> None:
    lines = [
        "# 수거 일정 추천 모델 — 요약 리포트",
        "",
        "위험도 스코어링 모델(4개 zone, macro F1 0.503)과 OR-Tools VRP 모듈을 연결해",
        "\"이번 주/이번 달에 어느 구간을, 며칠에 걸쳐, 몇 명 투입해서, 얼마의 비용으로",
        "수거하면 좋은지\"를 계산한 결과다.",
        "",
        "> ⚠️ **현재 완전 실측은 1/4 zone(한경면=차귀도)뿐.** 김녕리(구좌읍)는 인력 규모·톤수만",
        "> 실측이고 비용단가는 한경면과 공유하는 가정이다(하이브리드, 1/4 zone). 나머지 2/4 zone",
        "> (사계리·위미)은 정보공개포털 \"정보목록 건수\"를 활동량 proxy로 삼아 인력 규모를 추정한",
        "> 값이며, 실측이 아니다. 이 문서의 모든 수치는 이 한계를 전제로 읽어야 한다.",
        "",
        "## 1. 실측 vs 추정 — 어떤 수치가 실측이고 어떤 게 추정인가",
        "",
        "| 항목 | 값 | 신뢰도 | 출처 |",
        "|---|---|---|---|",
        f"| 1인 1일 인건비 단가 | {HANGYEONG_DAILY_WAGE_WON:,.0f}원 | 실측(한경면) → 전 zone 공통 가정 적용 | "
        "한경면 2025 인건비 400,813,000원 ÷ 4,959인일 (정보공개청구 청구5) |",
        f"| 한경면(차귀도) 2025년 연간 총비용 | {HANGYEONG_ANNUAL_TOTAL_WON:,}원 | 실측 | "
        "인건비+장비임차비+처리비 (정보공개청구 청구5·6) |",
    ]
    for _, row in ranking.iterrows():
        zone = row["zone"]
        confidence = ZONE_DATA_CONFIDENCE[zone]
        if "실측" in confidence and "추정" in confidence:
            # 하이브리드(현재 김녕리뿐): 정보공개청구가 아니라 제주시 제공 CSV가 출처.
            source = (
                "제주시 제공 CSV(바다환경지킴이_읍면동별_인원수.csv, 2025) - 인력·톤수는 실측, "
                "1인 1일 비용단가는 한경면 정보공개청구 실측치를 공유 가정"
            )
        elif confidence.startswith("실측"):
            source = f"{ZONE_TO_MYEON[zone]} 정보공개청구 회신"
        else:
            source = f"정보목록 {ZONE_INFO_LIST_COUNT[zone]}건 (한경면 50건 대비 비율) proxy"
        lines.append(f"| {zone} 투입 인력 규모 | {ZONE_PERSONNEL_ESTIMATE[zone]}명 | {confidence} | {source} |")
    lines += [
        "| 집하장 좌표 - 한경면(차귀도)·구좌읍(김녕리) | config.py 참고 | 실측(Google Places 지오코딩, 지번주소 기반 ±수십m 오차 가능) | "
        "제주시 제공 주소(해양쓰레기_집하장_위치.csv) 지오코딩 |",
        "| 차량 대수·적재용량·집하장 좌표(사계리·위미)·연료비 등 나머지 VRP 파라미터 | config.py 참고 | 가정치 | "
        "출처 없음 - README_optimization.md 매핑표 참고 |",
        "",
        "## 2. zone 우선순위 (risk_score 기준)",
        "",
        _to_markdown_table(ranking[["priority_rank", "zone", "risk_score", "confidence"]]),
        "",
        f"우선순위 상위 {len(ranking) - len(deprioritized_zones)}개 zone을 이번 라운드 수거 대상으로 삼고, "
        f"나머지 {len(deprioritized_zones)}개 zone({', '.join(deprioritized_zones) if deprioritized_zones else '없음'})은 "
        "상시 인력 대신 축소 운영(월 1회 점검) 대상으로 분류했다 (`config.CONFIG['priority_zone_count']` 기준).",
        "",
        "## 3. 추천 수거 스케줄",
        "",
        f"전체 {num_total_segments}개 세그먼트 중 우선순위 대상 세그먼트에 대해 OR-Tools로 산출한 "
        f"스케줄이다. 전체 표는 `{SCHEDULE_CSV}` 참고. 지도 시각화: `{MAP_OUTPUT}`.",
        "",
        _to_markdown_table(schedule.head(20)),
        "",
    ]
    if len(schedule) > 20:
        lines.append(f"(표 일부만 표시 - 전체 {len(schedule)}행은 CSV 참고)")
        lines.append("")

    lines += [
        "## 4. 현재 baseline 대비 절감 시나리오",
        "",
        "### 4-1. 라우팅 최적화 절감 — 필터링 효과와 순수 라우팅 효과 분리",
        "",
        "직전 버전은 \"42.6%(거리 98.3%)\" 하나의 숫자로 뭉뚱그려 보여줬는데, 이 값은 서로 다른 "
        "요인이 섞여 있어 그대로 읽으면 오해하기 쉽다. 아래에서 **(A) 순수 라우팅 순서 효과**와 "
        "**(B) 필터링+제약까지 합친 참고용 숫자**를 분리했다. 이 둘을 더하거나 같은 것으로 "
        "착각하지 말 것 - (B)는 (A)를 포함한 더 큰 효과다.",
        "",
        f"**(A) 순수 라우팅 순서 최적화 효과** (커버리지 완전히 동일 - {pure_routing_cmp['num_segments_compared']}개 "
        "세그먼트 기준)",
        "",
        f"OR-Tools가 이번 라운드에 실제로 방문한 {pure_routing_cmp['num_segments_compared']}개 세그먼트를 "
        f"그대로 두고, naive 순서({pure_routing_cmp['baseline_method']})로 방문했을 때와 OR-Tools 최적화 "
        "순서로 방문했을 때만 비교했다. **어떤 세그먼트를 방문할지는 완전히 동일하게 고정**했으므로, "
        "이 절감률은 순수하게 \"같은 곳을 어떤 순서로 도는가\"만 반영한다 - 필터링이나 하루 제약으로 "
        "인한 방문 개수 차이는 전혀 섞여 있지 않다.",
        "",
        "| 항목 | naive 순서 | OR-Tools 최적화 |",
        "|---|---|---|",
        f"| 비용 | {pure_routing_cmp['baseline_cost_won']:,}원 | {pure_routing_cmp['optimized_cost_won']:,}원 |",
        f"| 거리 | {pure_routing_cmp['baseline_distance_km']}km | {pure_routing_cmp['optimized_distance_km']}km |",
        "",
        f"**절감률(순수 라우팅 효과): 비용 {pure_routing_cmp['savings_pct']}%, 거리 "
        f"{pure_routing_cmp['distance_savings_pct']}%**",
        "",
        "**(B) 필터링+일일제약+라우팅 통합 효과** (참고용 - 서로 다른 커버리지: "
        f"baseline {combined_cmp['baseline_num_segments']}건 vs 최적화 {combined_cmp['optimized_num_segments']}건)",
        "",
        f"전체 {num_total_segments}개 세그먼트(필터링 이전, 4개 zone 전부)를 naive 순서로 다 방문했다고 "
        f"가정한 비용/거리와, 실제로 우선순위 zone 선정 + 하루 제약 + 라우팅 최적화를 전부 적용한 뒤 "
        f"방문한 {combined_cmp['optimized_num_segments']}건을 비교한 값이다. ⚠️ 이 숫자는 아래 세 가지 "
        "요인이 전부 섞여 있어 \"라우팅 최적화만의 효과\" 또는 \"필터링만의 효과\"로 읽으면 안 된다:",
        "",
        "1. zone 필터링 (우선순위 하위 zone을 대상에서 통째로 제외)",
        "2. 하루 용량/시간 제약으로 인한 방문 개수 축소 (우선순위 zone 안에서도 일부만 방문, 나머지는 다음 라운드로 보류)",
        "3. 순수 라우팅 순서 최적화 (= 위 (A)의 절감률)",
        "",
        f"| 항목 | naive 순서(전체 {num_total_segments}개) | 실제 운영(필터링+제약+최적화, "
        f"{combined_cmp['optimized_num_segments']}건) |",
        "|---|---|---|",
        f"| 비용 | {combined_cmp['baseline_cost_won']:,}원 | {combined_cmp['optimized_cost_won']:,}원 |",
        f"| 거리 | {combined_cmp['baseline_distance_km']}km | {combined_cmp['optimized_distance_km']}km |",
        "",
        f"**절감률(참고용, 3가지 요인 합산): 비용 {combined_cmp['savings_pct']}%, 거리 "
        f"{combined_cmp['distance_savings_pct']}%**",
        "",
        f"{combined_cmp['note']}",
        "",
        "### 4-2. 인력운영 절감 (\"zone당 인력 고정 운영\" vs \"위험도 기반 우선순위 재배치\")",
        "",
        "- **Scenario A (현재처럼 zone당 인력 고정 운영)**: 4개 zone 전부가 한경면과 동일한 "
        "연중 고정 인력 패턴(인건비 단가·근무일수·장비/처리비 비율)으로 운영된다고 가정한 연간 총비용.",
        "- **Scenario B (위험도 기반 우선순위 재배치)**: 우선순위 상위 zone은 Scenario A와 동일 "
        f"수준을 유지하고, 하위 zone은 월 1회 점검 수거(연 {REDUCED_VISITS_PER_YEAR}회, OR-Tools로 산출한 "
        "1회 방문 실비용 기반)로 축소.",
        "",
        "> ⚠️ **한경면 수치가 실측과 일치하는 것은 모델이 한경면의 실측 예산 항목을 입력값으로 "
        "직접 사용했기 때문이며, 이는 모델의 예측 정확도를 검증한 것이 아니라 계산 로직에 오류가 "
        "없음을 확인한 것이다.** 김녕리(구좌읍)는 인력 규모만 실측이고 비용단가는 한경면과 공유하는 "
        "가정이라 완전한 실측으로 보지 않는다(하이브리드로 별도 표시). 사계리·위미에 대한 결과는 "
        "아직 독립적으로 검증되지 않았다.",
        "",
        f"\"{labor_split['combined']['savings_pct']}%\"라는 합산 절감률 하나만 보면 이 중 완전 실측(한경면)·"
        "하이브리드(김녕리)·순수 추정(사계리·위미)이 얼마나 섞여 있는지 알 수 없다. 아래에서 세 구간으로 "
        "분리했다:",
        "",
        "| 구분 | Scenario A(원) | Scenario B(원) | 절감액(원) | 절감률 |",
        "|---|---|---|---|---|",
        f"| 한경면(차귀도, **완전 실측**) 단독 | {labor_split['measured']['scenario_a_won']:,} | "
        f"{labor_split['measured']['scenario_b_won']:,} | {labor_split['measured']['savings_won']:,} | "
        f"**{labor_split['measured']['savings_pct']}%** |",
        f"| 김녕리(구좌, **하이브리드** - 인력 실측/단가 공유가정) 단독 | {labor_split['hybrid']['scenario_a_won']:,} | "
        f"{labor_split['hybrid']['scenario_b_won']:,} | {labor_split['hybrid']['savings_won']:,} | "
        f"**{labor_split['hybrid']['savings_pct']}%** |",
        f"| 나머지 2개 zone(사계리·위미, **순수 추정**) 합산 | {labor_split['estimated']['scenario_a_won']:,} | "
        f"{labor_split['estimated']['scenario_b_won']:,} | {labor_split['estimated']['savings_won']:,} | "
        f"**{labor_split['estimated']['savings_pct']}%** |",
        f"| 전체 4개 zone 합산 (기존 헤드라인 수치) | {labor_split['combined']['scenario_a_won']:,} | "
        f"{labor_split['combined']['scenario_b_won']:,} | {labor_split['combined']['savings_won']:,} | "
        f"**{labor_split['combined']['savings_pct']}%** |",
        "",
        f"**한경면(완전 실측) 단독 절감률이 {labor_split['measured']['savings_pct']}%, 김녕리(하이브리드) 단독 "
        f"절감률이 {labor_split['hybrid']['savings_pct']}%인 이유**: 이번 라운드에서 차귀도·김녕리 둘 다 "
        "우선순위 상위 zone(top 2)으로 분류돼 Scenario A와 B 모두 동일한 수준(연중 고정 인력)을 유지하기 "
        "때문이다 - 계산 오류가 아니라 \"이번 시나리오에서는 실측/하이브리드 zone에 변화가 없다\"는 사실 "
        f"그대로다. 반대로 전체 절감액({labor_split['combined']['savings_won']:,}원)은 순수 추정 2개 zone "
        f"합산 절감액({labor_split['estimated']['savings_won']:,}원)과 정확히 같다 - 즉 "
        f"**\"{labor_split['combined']['savings_pct']}%\" 절감의 100%가 순수 추정치(사계리·위미)에서 나온다.** "
        "이 사실을 발표/보고서에서 숨기지 말 것.",
        "",
        f"{labor_cmp['note']}",
        "",
        "축소 운영(월 1회 점검) 대상 zone별 상세:",
        "",
    ]
    if reduced_visits:
        reduced_df = pd.DataFrame(
            [
                {
                    "zone": z,
                    "1회 방문 비용(원)": info["per_visit_cost_won"],
                    "연 방문횟수(가정)": info["visits_per_year"],
                    "연간 비용(원)": info["annual_cost_won"],
                    "1회 커버리지": f"{info['segments_covered_per_visit']}/{info['segments_total']}",
                }
                for z, info in reduced_visits.items()
            ]
        )
        lines.append(_to_markdown_table(reduced_df))
    else:
        lines.append("(축소 운영 대상 zone 없음 - priority_zone_count가 전체 zone 수와 같음)")
    lines.append("")

    lines += [
        "## 5. 한계와 정보공개청구 추가 회신 도착 시 교체 가이드",
        "",
        "이 리포트의 수치 중 완전 실측은 **한경면(=차귀도 zone) 인건비 단가와 2025년 연간 총비용뿐**이다.",
        "김녕리(=구좌읍)는 인력 규모·톤수만 제주시 제공 CSV로 실측 반영됐고 비용단가는 한경면과 공유하는",
        "가정이다(하이브리드). 나머지는 전부 추정 또는 가정이다. 아래는 `README_optimization.md`의 기존",
        "매핑표를 이번 작업 결과로 갱신·확장한 것이다 - 새 회신/자료가 오면 표시된 파일의 해당 값만",
        "교체하고 스크립트를 재실행하면 나머지 파이프라인은 코드 수정 없이 그대로 동작한다.",
        "",
        "| 교체 대상 | 현재 상태 | 어느 파일의 어느 값 | 교체할 정보공개청구/자료 |",
        "|---|---|---|---|",
        f"| 김녕리(구좌읍) 인력 규모 | ✅ **반영됨**: 실측 {ZONE_PERSONNEL_ESTIMATE['제주 김녕리']}명"
        "(제주시 제공 CSV, 2025) | `config.GIMNYEONG_ACTUAL_2025`/`ZONE_PERSONNEL_ESTIMATE`의 '제주 김녕리' | "
        "~~구좌읍 청구5(인력/인건비)~~ 완료 |",
        f"| 김녕리 1인 1일 비용단가 | 미반영 - 한경면 단가(80,825원/인일) 공유 가정 | "
        "`config.CONFIG['daily_wage_per_worker']` (zone별로 분리 안 됨) | 제주시 예산 자료가 읍면동별로 "
        "분리돼야 함(현재 시 전체 통합 예산이라 불가) - 구좌읍 청구5(인건비) 회신 필요 |",
        f"| 사계리(안덕면) 인력 규모 | 추정 {ZONE_PERSONNEL_ESTIMATE['제주 사계리']}명"
        f"(정보목록 {ZONE_INFO_LIST_COUNT['제주 사계리']}건 proxy) | 〃 '제주 사계리' | 안덕면 청구5(인력/인건비) |",
        f"| 위미(남원읍) 인력 규모 | 추정 {ZONE_PERSONNEL_ESTIMATE['제주 위미']}명"
        f"(정보목록 {ZONE_INFO_LIST_COUNT['제주 위미']}건 proxy) | 〃 '제주 위미' | "
        "남원읍 청구5(인력/인건비) - 근로계약 문서(87두4314) 존재 확인됨, 최우선 |",
        "| 인건비 단가가 zone마다 다를 가능성 | 한경면 단가(80,825원/인일)를 전 zone 공통 가정 | `config.CONFIG['daily_wage_per_worker']` | 각 읍면동 청구5 회신으로 zone별 단가 분리 확인 시 `daily_wage_per_worker`를 zone별 dict로 확장 필요 |",
        "| 다른 3개 zone의 실측 예산(장비임차비+처리비) | 한경면 실측 비율로 proxy 확장(김녕리 포함 - 예산이 시 전체 통합이라 분리 불가) | `baseline.compute_zone_annual_equipment_disposal_cost` | 각 읍면동 청구6(예산집행) 회신 - 김녕리는 구좌읍만 분리된 예산 자료 필요 |",
        "| 축소 운영 방문 횟수(연 12회 가정) | 근거 없는 가정치 | `generate_recommendation.REDUCED_VISITS_PER_YEAR` | 실제 저위험 zone 수거 주기 관련 문서(있다면) |",
        "| 차귀도 배편비용(20,000원) 단위 미확인 | 계산에 미반영 | `config.HANGYEONG_ACTUAL_2025['차귀도_배편비용']` | 한경면 회신 원문 재확인 (1인당 vs 대절당) |",
        "| 집하장 좌표 - 한경면(차귀도)·구좌읍(김녕리) | ✅ **반영됨**: Google Places 지오코딩 실좌표를 `PROVISIONAL_DEPOTS`에 직접 반영(±수십m 오차 가능, 지번주소 기반) | `config.JEJUSI_DEPOT_COORDS`/`PROVISIONAL_DEPOTS` | ~~수동 지오코딩~~ 완료 |",
        "| 집하장 좌표 - 사계리(안덕면)·위미(남원읍) | 미반영 - 9개 집하장 목록(제주시 관할)에 없음(안덕면·남원읍은 서귀포시 관할이라 별도 자료 필요), 잠정 좌표 유지 | `config.PROVISIONAL_DEPOTS` | 안덕면·남원읍 집하장 위치 자료 필요 |",
        "| 차량 대수·적재용량 등 | 잠정 가정치 | `config.py` PROVISIONAL_PARAMS | README_optimization.md 기존 매핑표 참고 (청구4 등) |",
        "",
        "**대회 발표 관점**: 이 프로젝트는 \"4개 zone 중 완전 실측은 1개, 하이브리드 1개뿐이다\"라는 사실을",
        "숨기지 않고, 실측 zone(차귀도)에서는 계산이 실측치와 정확히 일치함을 보여주는 것으로 방법론의",
        "정합성을 증명하며, 하이브리드 zone(김녕리)은 어느 부분이 실측이고 어느 부분이 가정인지 분리해서",
        "제시하고, 나머지 2개 zone은 명시적으로 라벨링된 추정치로 제시하는 \"정직한 불확실성\" 접근을 취한다.",
        "",
    ]

    lines += _build_jejusi_trend_section()

    SUMMARY_MD.parent.mkdir(parents=True, exist_ok=True)
    SUMMARY_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"→ {SUMMARY_MD} 저장 완료")


def _build_jejusi_trend_section() -> list:
    """제주시 제공 월별 수거현황 CSV 기반 계절성/연도별 추세 분석 섹션(참고, 신규).

    ⚠️ 이 섹션의 분석 결과는 스케줄링(추천 수거일 배정)에 아직 반영되지 않는다 -
    반영 여부는 별도 검토 대상이라는 점을 리포트에도 명시한다."""
    trend = summarize_jejusi_trend()
    gj = trend["gimnyeong_seasonality"]
    hg = trend["hangyeong_seasonality"]
    yearly = trend["yearly_trend"]

    lines = [
        "## 6. 제주시 전체 월별/연도별 수거량 추세 (참고, 신규)",
        "",
        "제주시가 제공한 `제주시_읍면동별_월별_해양쓰레기_수거현황.csv`(2020~2026, 14개 읍면동)로 "
        "구좌읍(김녕리 zone)·한경면(차귀도 zone)의 월별 계절성과, 제주시 전체 연도별 총량 추세를 "
        "분석했다. ⚠️ **이 분석 결과는 아직 스케줄링(추천 수거일 배정)에 반영하지 않았다** - "
        "월별 가중치로 실제 반영하려면 별도 설계/검증이 필요하다는 게 이번 분석의 결론이고, 아래는 "
        "분석 결과 리포팅에 그친다.",
        "",
        "### 6-1. 구좌읍·한경면 월별 계절성",
        "",
        f"2020~2025년(완결 연도, 2026년은 4월까지만 있어 제외) 월별 수거량 비중(%)을 합산한 결과, "
        f"두 지역 모두 **겨울철(1~2월)에 뚜렷하게 몰리고 여름철(6~9월)에 가장 낮은** 동일한 계절성을 "
        "보인다 - 관광 성수기(여름)가 아니라 겨울철 북서계절풍/파랑에 의한 해안 표착 쓰레기 증가와 "
        "일치하는 패턴으로 보이나, 이 리포트는 원인을 검증하지 않았고 관측된 패턴만 기술한다.",
        "",
        "| 지역 | 성수기(비중 최대) | 비수기(비중 최소) | 성수기/균등분배 배율 |",
        "|---|---|---|---|",
        f"| 구좌읍(김녕리 zone) | {gj['peak_month']} ({gj['peak_share_pct']}%) | "
        f"{gj['trough_month']} ({gj['trough_share_pct']}%) | {gj['peak_to_uniform_ratio']}배 |",
        f"| 한경면(차귀도 zone) | {hg['peak_month']} ({hg['peak_share_pct']}%) | "
        f"{hg['trough_month']} ({hg['trough_share_pct']}%) | {hg['peak_to_uniform_ratio']}배 |",
        "",
        "⚠️ 이 계절성이 확인됐다고 해서 `generate_recommendation.py`의 스케줄링을 지금 바꾸지는 "
        "않았다 - risk_score는 여전히 zone 단위 고정값이라 월별 가중치를 어떻게 결합할지(예: "
        "risk_score × 해당 월 비중으로 우선순위 재계산할지, 혹은 별도 계절 보정 계수를 둘지)는 "
        "설계 검토가 필요하다. 향후 반영 시 이 표의 `monthly_share_pct`(`jejusi_trend.compute_myeon_seasonality` "
        "반환값)를 월별 가중치 후보로 쓸 수 있다.",
        "",
        "### 6-2. 제주시 전체 연도별 수거량 추세 (baseline 비교 맥락)",
        "",
    ]

    yearly_rows = "\n".join(
        f"| {int(r['연도'])} | {r['계']:,.1f} |" for _, r in yearly.iterrows()
    )
    lines += [
        "| 연도 | 제주시 전체 수거량(톤) |",
        "|---|---|",
        yearly_rows,
        "",
        "2021년(15,924톤)이 다른 해 대비 두드러지게 높고, 2022~2025년은 대체로 4,700~6,100톤 "
        "범위에서 등락한다 - 뚜렷한 증가 또는 감소 추세라기보다는 연도별 변동성이 큰 패턴에 가깝다 "
        "(2026년은 4월까지 누계 1,838.2톤으로 진행 중인 값이라 연간 비교에서 제외했다). 이 프로젝트의 "
        "baseline/절감 시나리오(4절)는 특정 라운드(2026-07-15~17) 스냅샷 기준이므로, 이 연도별 변동성을 "
        "감안하면 절감률 수치를 \"매년 반복되는 고정값\"으로 해석하지 않도록 주의해야 한다.",
        "",
    ]
    return lines


def _write_savings_json(
    ranking: pd.DataFrame,
    pure_routing_cmp: dict,
    combined_cmp: dict,
    labor_cmp: dict,
    labor_split: dict,
    reduced_visits: dict,
) -> None:
    """recommendation_summary.md 4절과 동일한 계산 결과를 기계 판독 가능한 JSON으로도
    저장 - scripts/build_map_data.py가 이 파일을 읽어 coastline_map.html에 절감
    시나리오 카드를 그대로 반영한다. 숫자를 markdown에서 다시 파싱하지 않고, 이미
    계산된 dict를 그대로 직렬화하므로 두 출력물(md/json)이 항상 같은 값을 가리킨다."""
    payload = {
        "note": "⚠️ 완전 실측 1/4 zone(차귀도), 하이브리드 1/4 zone(김녕리, 인력만 실측) - 나머지 2개 zone(사계리·위미)은 추정치",
        "zones": {
            row["zone"]: {
                "priority_rank": int(row["priority_rank"]),
                "risk_score": float(row["risk_score"]),
                "confidence": row["confidence"],
            }
            for _, row in ranking.iterrows()
        },
        "routing_savings": {
            "pure": {
                "label": "순수 라우팅 순서 최적화 효과",
                "segments_compared": pure_routing_cmp["num_segments_compared"],
                "savings_pct": pure_routing_cmp["savings_pct"],
                "distance_savings_pct": pure_routing_cmp["distance_savings_pct"],
                "baseline_cost_won": pure_routing_cmp["baseline_cost_won"],
                "optimized_cost_won": pure_routing_cmp["optimized_cost_won"],
                "note": pure_routing_cmp["note"],
            },
            "combined_reference": {
                "label": "필터링+일일제약+라우팅 통합 효과 (참고용, 커버리지 상이)",
                "baseline_num_segments": combined_cmp["baseline_num_segments"],
                "optimized_num_segments": combined_cmp["optimized_num_segments"],
                "savings_pct": combined_cmp["savings_pct"],
                "distance_savings_pct": combined_cmp["distance_savings_pct"],
                "baseline_cost_won": combined_cmp["baseline_cost_won"],
                "optimized_cost_won": combined_cmp["optimized_cost_won"],
                "note": combined_cmp["note"],
            },
        },
        "labor_savings": {
            "measured": {
                "label": "한경면(차귀도, 완전 실측) 단독",
                **labor_split["measured"],
            },
            "hybrid": {
                "label": "김녕리(구좌, 하이브리드 - 인력 실측/단가 공유가정) 단독",
                **labor_split["hybrid"],
            },
            "estimated": {
                "label": "나머지 2개 zone(사계리·위미, 순수 추정) 합산",
                **labor_split["estimated"],
            },
            "combined": {
                "label": "전체 4개 zone 합산",
                **labor_split["combined"],
            },
            "note": labor_cmp["note"],
        },
        "reduced_visit_zones": {
            zone: {
                "per_visit_cost_won": info["per_visit_cost_won"],
                "visits_per_year": info["visits_per_year"],
                "annual_cost_won": info["annual_cost_won"],
                "coverage": f"{info['segments_covered_per_visit']}/{info['segments_total']}",
            }
            for zone, info in reduced_visits.items()
        },
    }

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    SAVINGS_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"→ {SAVINGS_JSON} 저장 완료")


def main() -> None:
    print("=" * 60)
    print("⚠️  완전 실측 1/4 zone(차귀도), 하이브리드 1/4 zone(김녕리, 인력만 실측) - 나머지 2개 zone(사계리·위미)은 추정치")
    print("=" * 60)
    describe_data_confidence()

    print("\n" + "=" * 60)
    print("[1/7] 세그먼트 데이터 로드")
    print("=" * 60)
    segments = load_segments_or_dummy()
    print(f"전체 세그먼트: {len(segments)}개")

    print("\n" + "=" * 60)
    print("[2/7] zone 우선순위 산정 (risk_score 기준)")
    print("=" * 60)
    ranking = build_zone_priority_ranking(segments)
    print(ranking.to_string(index=False))

    print("\n" + "=" * 60)
    print("[3/7] 우선순위 zone 필터링 + 예상 수거량 추정")
    print("=" * 60)
    top = filter_priority_zones(segments, CONFIG["priority_zone_count"])
    top = add_estimated_demand(top)
    priority_zones = top["zone"].unique().tolist()
    deprioritized_zones = [z for z in ranking["zone"] if z not in priority_zones]

    print("\n" + "=" * 60)
    print("[4/7] VRP 최적화 (우선순위 zone, 다중 라운드)")
    print("=" * 60)
    round_results = run_multi_round(top, CONFIG, max_rounds=MAX_ROUNDS, time_limit_sec=TIME_LIMIT_SEC)

    print("\n" + "=" * 60)
    print("[5/7] 우선순위 하위 zone 축소 운영(월 1회 점검) 비용 추정")
    print("=" * 60)
    reduced_visits = {}
    for zone in deprioritized_zones:
        info = estimate_reduced_zone_visit(zone, segments, CONFIG)
        reduced_visits[zone] = info
        print(
            f"  {zone}: 1회 방문 비용 {info['per_visit_cost_won']:,}원 "
            f"({info['segments_covered_per_visit']}/{info['segments_total']}개 세그먼트 커버) "
            f"-> 연 {info['visits_per_year']}회 = {info['annual_cost_won']:,}원/년"
        )

    print("\n" + "=" * 60)
    print("[6/7] 추천 스케줄 생성 + 저장 + 지도 시각화")
    print("=" * 60)
    schedule = build_recommended_schedule(round_results, ranking, reduced_visits, CONFIG)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    schedule.to_csv(SCHEDULE_CSV, index=False, encoding="utf-8-sig")
    print(f"→ {SCHEDULE_CSV} 저장 완료 ({len(schedule)}행)")

    first_round = round_results[0]
    confidence_note = (
        "⚠️ 완전 실측 1/4 zone(차귀도=한경면), 하이브리드 1/4 zone(김녕리=구좌읍, 인력만 실측). "
        "나머지 2개 zone(사계리·위미)은 정보목록 건수 proxy 추정치."
    )
    plot_routes_folium(
        first_round, first_round["nodes"], output_path=str(MAP_OUTPUT), confidence_note=confidence_note
    )

    print("\n" + "=" * 60)
    print("[7/7] baseline 대비 절감 시나리오 계산")
    print("=" * 60)
    # (A) 순수 라우팅 효과: OR-Tools가 실제 방문한 세그먼트와 동일한 집합을 naive 순서로 방문했을 때 비교
    pure_routing_cmp = compute_pure_routing_savings(first_round, first_round["nodes"], CONFIG, baseline_method=BASELINE_METHOD)
    # (B) 참고용 통합 효과: 필터링 이전 전체 세그먼트를 naive 순서로 방문 vs 실제 운영(필터링+제약+최적화)
    full_segments_with_demand = add_estimated_demand(segments.copy())
    full_nodes = build_nodes(full_segments_with_demand, CONFIG["depot_location"])
    combined_cmp = compute_combined_filtering_and_routing_savings(
        first_round, full_nodes, CONFIG, baseline_method=BASELINE_METHOD
    )

    reduced_annual_cost = {z: info["annual_cost_won"] for z, info in reduced_visits.items()}
    labor_cmp = compare_priority_reallocation(priority_zones, reduced_annual_cost, CONFIG)
    labor_split = split_reallocation_savings_by_confidence(labor_cmp)

    print(
        f"  [라우팅 절감 - 순수 효과] 동일 {pure_routing_cmp['num_segments_compared']}개 세그먼트 기준, "
        f"절감률 {pure_routing_cmp['savings_pct']}%"
    )
    print(
        f"  [라우팅 절감 - 참고용 통합 효과] 필터링+제약+최적화 합산, 절감률 {combined_cmp['savings_pct']}% "
        f"(커버 {combined_cmp['baseline_num_segments']}건 -> {combined_cmp['optimized_num_segments']}건)"
    )
    print(
        f"  [인력운영 절감] 전체 {labor_cmp['savings_pct']}% "
        f"(한경면 완전실측 단독 {labor_split['measured']['savings_pct']}%, "
        f"김녕리 하이브리드 단독 {labor_split['hybrid']['savings_pct']}%, "
        f"나머지 2zone 순수추정 합산 {labor_split['estimated']['savings_pct']}%)"
    )

    _write_summary_md(
        ranking, schedule, pure_routing_cmp, combined_cmp, labor_cmp, labor_split,
        reduced_visits, deprioritized_zones, len(segments)
    )
    _write_savings_json(ranking, pure_routing_cmp, combined_cmp, labor_cmp, labor_split, reduced_visits)

    print("\n" + "=" * 60)
    print("완료. 산출물:")
    print("=" * 60)
    print(f"  - {SCHEDULE_CSV}")
    print(f"  - {MAP_OUTPUT}")
    print(f"  - {SUMMARY_MD}")
    print(
        "⚠️  daily_wage_per_worker 및 차귀도 zone 비용은 완전 실측, 김녕리 zone은 인력·톤수만 실측"
        "(비용단가는 공유 가정 - 하이브리드), 나머지 2개 zone(사계리·위미) 인력규모와 그로부터 "
        "파생된 값은 전부 proxy 추정치입니다 (README_optimization.md 참고)"
    )


if __name__ == "__main__":
    main()
