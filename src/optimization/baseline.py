"""
baseline 비용 계산 - "지금 방식이면 비용이 얼마나 드는가"를 근사해서 OR-Tools
최적화 결과와 절감률을 비교하기 위한 모듈.

⚠️ **4개 zone 중 완전 실측 baseline이 있는 곳은 한경면(=차귀도 zone) 1곳뿐이다**
(정보공개청구 청구5·6 회신 도착, `config.HANGYEONG_ACTUAL_2025` 참고 - 2025년
연간 총비용 5.63억원). 김녕리(=구좌읍)는 인력 규모(`config.GIMNYEONG_PERSON_DAYS_2025`)만
제주시 제공 CSV로 실측 반영됐고, 비용단가는 여전히 한경면 실측 단가를 공유하는
가정이라 하이브리드 상태다 - "measured"가 아니라 "hybrid"로 별도 분류해야 한다
(`split_reallocation_savings_by_confidence` 참고). 나머지 2개 zone(사계리·위미)은
아직 예산·인력 회신이 없어 이 모듈의 `compute_zone_annual_total_cost()` 계열 함수가
한경면 실측 패턴(인건비 단가·근무일수·장비/처리비 비율)을 인력규모 proxy로 확장한
"추정 baseline"을 대신 제공한다 - 실측이 아님을 모든 호출부에서 명시할 것.

이 파일에는 두 종류의 baseline이 있다:
  1. **라우팅 baseline** (`compute_baseline_cost`/`compare_to_baseline`, 기존):
     "zone별로 세그먼트를 순서대로(또는 거리순으로) 그냥 다 도는" 단순 순회 대비
     OR-Tools 최적화의 절감률. real_budget_won을 넘기면 실측 예산 기준으로도 비교 가능.
  2. **인력운영 baseline** (`compute_zone_annual_total_cost`/`compare_priority_reallocation`,
     신규): "zone당 인력을 한경면과 동일한 패턴으로 연중 고정 배치"하는 현재 방식 대비
     "위험도 기반으로 우선순위 zone에 집중 배치"하는 방식의 연간 비용 절감 시나리오.
"""

import sys
import os
from typing import Optional

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.optimization.config import (  # noqa: E402
    CONFIG,
    HANGYEONG_ACTUAL_2025,
    HANGYEONG_PERSON_DAYS_2025,
    HANGYEONG_TOTAL_PERSONNEL,
    GIMNYEONG_PERSON_DAYS_2025,
    ZONE_PERSONNEL_ESTIMATE,
    ZONE_DATA_CONFIDENCE,
    ZONE_LABOR_COST_TIER,
    SAGYE_ACTUAL_TONNAGE,
    WIMI_ACTUAL_TONNAGE,
)
from src.optimization.route_optimizer import build_distance_matrix_km  # noqa: E402

# 한경면(=차귀도 zone) 2025년 실측 장비임차비+처리비 (인건비는 별도로 daily_wage 경로로 반영).
HANGYEONG_EQUIP_DISPOSAL_WON = (
    HANGYEONG_ACTUAL_2025["budget_2025"]["장비임차비"] + HANGYEONG_ACTUAL_2025["budget_2025"]["처리비"]
)


def compute_baseline_cost(nodes: pd.DataFrame, config: dict = None, method: str = "sequential") -> dict:
    """최적화를 전혀 안 한 상태의 zone별 순회 비용을 근사 계산.

    method:
      - "sequential": 데이터에 있는 순서 그대로 depot -> 세그먼트들 -> depot 순회
      - "nearest_neighbor": 매 지점에서 가장 가까운 미방문 세그먼트로 이동(그리디) -
        "거리순으로 순회"에 해당. 최적화는 아니지만 sequential보다는 덜 비효율적이라
        더 관대한(그래도 여전히 비최적) 비교 기준을 원할 때 사용.

    capacity/시간 제약은 적용하지 않음(baseline은 "그냥 다 돈다"는 가정) - 그래서
    최적화 결과와 커버 세그먼트 수가 다를 수 있는 점에 유의해서 비교해야 함
    (compare_to_baseline이 이 차이를 같이 보여줌).
    """
    if config is None:
        config = CONFIG

    depots = config["depot_location"]
    depot_zones = list(depots.keys())
    num_depots = len(depot_zones)

    dist_matrix_km = build_distance_matrix_km(nodes)
    fuel_cost_per_km = config["fuel_cost_per_km"] * config["objective_weight_distance"]
    labor_cost = int(
        round(config["workers_per_vehicle"] * config["daily_wage_per_worker"] * config["objective_weight_labor"])
    )

    routes = []
    total_distance_km = 0.0
    total_cost_won = 0
    num_covered = 0

    for depot_idx, zone in enumerate(depot_zones):
        zone_node_indices = nodes.index[(nodes["zone"] == zone) & (~nodes["is_depot"])].tolist()
        if not zone_node_indices:
            continue

        if method == "nearest_neighbor":
            order = _nearest_neighbor_order(depot_idx, zone_node_indices, dist_matrix_km)
        else:
            order = zone_node_indices  # 데이터에 있는 순서 그대로

        visit_sequence = [depot_idx] + order + [depot_idx]
        route_distance_km = sum(
            dist_matrix_km[visit_sequence[i]][visit_sequence[i + 1]] for i in range(len(visit_sequence) - 1)
        )
        route_cost = int(round(route_distance_km * fuel_cost_per_km)) + labor_cost

        routes.append(
            {
                "depot_zone": zone,
                "num_segments": len(order),
                "distance_km": round(route_distance_km, 2),
                "cost_won": route_cost,
            }
        )
        total_distance_km += route_distance_km
        total_cost_won += route_cost
        num_covered += len(order)

    return {
        "method": method,
        "routes": routes,
        "total_distance_km": round(total_distance_km, 2),
        "total_cost_won": total_cost_won,
        "num_covered": num_covered,
        "num_total": len(nodes) - num_depots,
    }


def _nearest_neighbor_order(start_node: int, candidates: list, dist_matrix_km) -> list:
    remaining = set(candidates)
    order = []
    current = start_node
    while remaining:
        nxt = min(remaining, key=lambda node: dist_matrix_km[current][node])
        order.append(nxt)
        remaining.remove(nxt)
        current = nxt
    return order


def compare_to_baseline(optimized_result: dict, nodes: pd.DataFrame, config: dict = None,
                         baseline_method: str = "sequential", real_budget_won: Optional[int] = None) -> dict:
    """최적화 결과 vs baseline 비교. real_budget_won을 주면(정보공개청구 6번 회신
    도착 후) 계산된 baseline 대신 실측 예산을 기준으로 절감률을 계산한다."""
    baseline = compute_baseline_cost(nodes, config, method=baseline_method)

    if real_budget_won is not None:
        baseline_cost = real_budget_won
        baseline_source = "실측(정보공개청구 6번 회신)"
    else:
        baseline_cost = baseline["total_cost_won"]
        baseline_source = f"가정치(baseline method={baseline_method}, 실측 예산 도착 전까지 참고용)"

    optimized_cost = optimized_result["total_cost_won"]
    savings_won = baseline_cost - optimized_cost
    savings_pct = (savings_won / baseline_cost * 100) if baseline_cost else 0.0

    distance_savings_pct = (
        (baseline["total_distance_km"] - optimized_result["total_distance_km"]) / baseline["total_distance_km"] * 100
        if baseline["total_distance_km"]
        else 0.0
    )

    return {
        "baseline_source": baseline_source,
        "baseline_cost_won": baseline_cost,
        "baseline_distance_km": baseline["total_distance_km"],
        "baseline_num_covered": baseline["num_covered"],
        "optimized_cost_won": optimized_cost,
        "optimized_distance_km": optimized_result["total_distance_km"],
        "optimized_num_covered": optimized_result["num_covered"],
        "savings_won": savings_won,
        "savings_pct": round(savings_pct, 1),
        "distance_savings_pct": round(distance_savings_pct, 1),
        "note": (
            "baseline은 capacity/시간 제약 없이 전부 도는 가정이라 optimized_num_covered가 "
            "더 적을 수 있음(최적화 쪽은 하루 제약 안에서 우선순위 높은 곳부터 채택하고 "
            "나머지는 다음 라운드로 보류하기 때문) - 커버리지 차이를 감안해서 비교할 것\n"
            "⚠️ 이 함수 하나로 나온 절감률은 zone 필터링(어떤 세그먼트를 아예 대상에서 뺐는지) "
            "효과와 순수 라우팅 순서 최적화 효과가 섞여 있다. 두 효과를 분리하려면 "
            "compute_pure_routing_savings()와 compute_combined_filtering_and_routing_savings()를 "
            "함께 쓸 것 (generate_recommendation.py가 이 방식을 사용함)."
        ),
    }


def compute_pure_routing_savings(
    optimized_result: dict, nodes: pd.DataFrame, config: dict = None, baseline_method: str = "sequential"
) -> dict:
    """[분리 baseline 1/2] 순수 라우팅 순서 최적화 효과만 측정.

    OR-Tools가 이번 라운드(하루)에 실제로 방문한 세그먼트와 **완전히 동일한 집합**을
    naive 순서(baseline_method)로 방문했을 때의 비용/거리와, OR-Tools가 최적화한
    순서로 방문했을 때를 비교한다. 방문 개수(커버리지)를 정확히 고정하기 때문에
    "어떤 세그먼트를 아예 대상에서 뺐는지"(zone 필터링)나 "하루 제약 때문에 못 간
    나머지"(다음 라운드 보류) 효과가 전혀 섞이지 않는다 - 오직 "같은 곳을 어떤
    순서로 도는가"만 비교한다.

    ⚠️ '동일 집합'은 우선순위 필터링된 전체(예: 860개)가 아니라 OR-Tools가 이번
    라운드에 실제로 방문한 세그먼트(예: 55개)다. 860개 전부를 하루 안에 도는 것은
    시간/용량 제약상 이 모델 자체에서 애초에 불가능하므로 "같은 860개를 순서만 바꿔
    방문"이라는 비교는 성립하지 않는다 - 그래서 실제로 방문한 세그먼트 수를 기준으로 삼는다.
    """
    if config is None:
        config = CONFIG
    visited_segment_ids = [seg_id for route in optimized_result["routes"] for seg_id in route["segment_ids"]]
    subset_nodes = nodes[nodes["is_depot"] | nodes["node_id"].isin(visited_segment_ids)].reset_index(drop=True)

    baseline = compute_baseline_cost(subset_nodes, config, method=baseline_method)
    optimized_cost = optimized_result["total_cost_won"]
    optimized_distance = optimized_result["total_distance_km"]

    savings_won = baseline["total_cost_won"] - optimized_cost
    savings_pct = (savings_won / baseline["total_cost_won"] * 100) if baseline["total_cost_won"] else 0.0
    distance_savings_pct = (
        (baseline["total_distance_km"] - optimized_distance) / baseline["total_distance_km"] * 100
        if baseline["total_distance_km"]
        else 0.0
    )

    return {
        "num_segments_compared": len(visited_segment_ids),
        "baseline_method": baseline_method,
        "baseline_cost_won": baseline["total_cost_won"],
        "baseline_distance_km": baseline["total_distance_km"],
        "optimized_cost_won": optimized_cost,
        "optimized_distance_km": optimized_distance,
        "savings_won": savings_won,
        "savings_pct": round(savings_pct, 1),
        "distance_savings_pct": round(distance_savings_pct, 1),
        "note": (
            f"동일한 {len(visited_segment_ids)}개 세그먼트를 naive 순서({baseline_method})로 방문 "
            "vs OR-Tools 최적화 순서로 방문했을 때의 순수 라우팅 효과. 커버리지가 완전히 동일하므로 "
            "필터링/일일 제약 효과는 포함돼 있지 않다."
        ),
    }


def compute_combined_filtering_and_routing_savings(
    optimized_result: dict, full_nodes: pd.DataFrame, config: dict = None, baseline_method: str = "sequential"
) -> dict:
    """[분리 baseline 2/2, 참고용] 우선순위 zone 선정 + 라우팅 최적화가 섞인 '기존 방식' 절감률.

    full_nodes는 우선순위 필터링을 적용하기 **이전** 전체 세그먼트(예: 4개 zone 1,304개) +
    depot으로 구성해야 한다 - 즉 "필터링을 아예 안 했다면"이라는 가정의 baseline.

    ⚠️ 이름과 달리 실제로는 세 가지 요인이 섞여 있다:
      1) zone 필터링 (우선순위 하위 zone을 대상에서 통째로 제외)
      2) 하루 용량/시간 제약으로 인한 방문 개수 축소 (우선순위 zone 안에서도 일부만 방문)
      3) 순수 라우팅 순서 최적화
    이 숫자 하나만으로는 "필터링이 얼마나 기여했는지"를 분리할 수 없다 - 반드시
    compute_pure_routing_savings() 결과와 나란히 제시해서, 독자가 "합친 효과"와
    "순수 라우팅 효과"를 구분할 수 있게 해야 한다.
    """
    if config is None:
        config = CONFIG
    baseline = compute_baseline_cost(full_nodes, config, method=baseline_method)
    optimized_cost = optimized_result["total_cost_won"]
    optimized_distance = optimized_result["total_distance_km"]

    savings_won = baseline["total_cost_won"] - optimized_cost
    savings_pct = (savings_won / baseline["total_cost_won"] * 100) if baseline["total_cost_won"] else 0.0
    distance_savings_pct = (
        (baseline["total_distance_km"] - optimized_distance) / baseline["total_distance_km"] * 100
        if baseline["total_distance_km"]
        else 0.0
    )

    return {
        "baseline_num_segments": baseline["num_covered"],
        "optimized_num_segments": optimized_result["num_covered"],
        "baseline_method": baseline_method,
        "baseline_cost_won": baseline["total_cost_won"],
        "baseline_distance_km": baseline["total_distance_km"],
        "optimized_cost_won": optimized_cost,
        "optimized_distance_km": optimized_distance,
        "savings_won": savings_won,
        "savings_pct": round(savings_pct, 1),
        "distance_savings_pct": round(distance_savings_pct, 1),
        "note": (
            "⚠️ zone 필터링 + 하루 용량/시간 제약으로 인한 방문 개수 축소 + 라우팅 순서 최적화가 "
            "전부 섞인 참고용 숫자다(\"필터링 효과\"라고만 부르면 부정확함). 순수 라우팅 효과만 "
            "보려면 compute_pure_routing_savings() 결과를 볼 것."
        ),
    }


# ============================================================
# 인력운영 baseline — "zone당 인력 고정 운영" vs "위험도 기반 우선순위 재배치"
# ============================================================
# ⚠️ 아래 함수들은 위의 라우팅 baseline과 별개다. 라우팅 baseline은 "같은 세그먼트를
# 얼마나 효율적으로 도는가"(거리/연료비 절감)를 비교하고, 여기서는 "zone마다 인력을
# 얼마나 배치하는가"(인건비+장비/처리비 절감)를 비교한다. 실측은 차귀도(한경면) 1개
# zone뿐이므로, 이 절감률은 "1/4 zone 실측 + 3/4 zone 추정"을 반드시 함께 표기할 것.


def compute_zone_annual_person_days(zone: str) -> float:
    """zone의 연간 총 투입 인일(person-days) 추정.

    한경면(차귀도)의 실측 근무 패턴(2025년 4,959인일 / 38명, `config.HANGYEONG_PERSON_DAYS_2025`
    참고)을 그대로 유지한 채, 인원수만 zone별 추정치(`config.ZONE_PERSONNEL_ESTIMATE`)로
    비례 조정한다. 차귀도 자신은 ratio=1이라 실측치(4,959인일)를 그대로 돌려준다.

    ⚠️ 김녕리(구좌읍)는 예외다 - 한경면의 근무 패턴 비율을 적용하지 않고
    `config.GIMNYEONG_PERSON_DAYS_2025`(실측 인원 30명 × 구좌읍 자체의 연중 근무일수
    가정)를 직접 돌려준다. 한경면은 계절에 따라 인력 구성이 바뀌지만(바다환경지킴이
    3~10월/일시사역 11~2월), 구좌읍 CSV는 그런 계절 구분 없이 연간 단일 인원수만
    제공하므로 한경면 비율을 그대로 곱하면 구좌읍의 실제 근무 패턴과 무관한 값이
    나온다 - 그래서 구좌읍 자체 인일수 계산을 따로 쓴다.
    """
    if zone == "제주 김녕리":
        return GIMNYEONG_PERSON_DAYS_2025["total_person_days"]
    ratio = ZONE_PERSONNEL_ESTIMATE[zone] / HANGYEONG_TOTAL_PERSONNEL
    return HANGYEONG_PERSON_DAYS_2025["total_person_days"] * ratio


def compute_zone_annual_labor_cost(zone: str, config: dict = None) -> float:
    """zone의 '한경면과 동일한 연중 고정 인력 패턴으로 운영' 연간 인건비 추정(원).
    차귀도는 이 계산이 실측 인건비(400,813,000원)를 그대로 재현한다(반올림 오차만 있음) -
    daily_wage_per_worker 자체가 이 역산에서 나온 값이기 때문(config.py 참고)."""
    if config is None:
        config = CONFIG
    return compute_zone_annual_person_days(zone) * config["daily_wage_per_worker"]


def compute_zone_annual_equipment_disposal_cost(zone: str) -> float:
    """zone의 장비임차비+처리비 연간 추정(원). 차귀도는 실측(162,594,000원),
    나머지 3개 zone(김녕리 포함)은 인력규모 비율(labor cost와 동일한 proxy 비율)로
    근사한 추정치. ⚠️ 김녕리는 인력 규모 자체는 실측(30명)이지만, 제주시가 제공한
    예산 자료가 읍면동별로 분리되지 않은 시 전체 통합 예산이라 장비/처리비를
    독립적으로 뽑아낼 수 없다 - 그래서 이 함수 안에서는 여전히 한경면 비율로
    근사한 추정치를 쓴다(config.py의 하이브리드 라벨과 일치)."""
    ratio = ZONE_PERSONNEL_ESTIMATE[zone] / HANGYEONG_TOTAL_PERSONNEL
    return HANGYEONG_EQUIP_DISPOSAL_WON * ratio


def compute_zone_annual_total_cost(zone: str, config: dict = None) -> dict:
    """zone의 '현재처럼 고정 인력 운영' 연간 총비용(인건비+장비/처리비) + 데이터 신뢰도 라벨."""
    labor = compute_zone_annual_labor_cost(zone, config)
    equip = compute_zone_annual_equipment_disposal_cost(zone)
    return {
        "zone": zone,
        "labor_won": round(labor),
        "equipment_disposal_won": round(equip),
        "total_won": round(labor + equip),
        "confidence": ZONE_DATA_CONFIDENCE[zone],
    }


def compute_fixed_operation_baseline(zones: list = None, config: dict = None) -> dict:
    """'현재처럼 zone당 인력 고정 운영'을 지정된 zones(기본: 4개 전부)에 적용했다고
    가정한 연간 총비용 합계. Scenario A(비교의 기준선)로 사용."""
    if config is None:
        config = CONFIG
    if zones is None:
        zones = list(ZONE_PERSONNEL_ESTIMATE.keys())
    per_zone = [compute_zone_annual_total_cost(z, config) for z in zones]
    return {
        "per_zone": per_zone,
        "total_won": sum(z["total_won"] for z in per_zone),
    }


def compare_priority_reallocation(
    priority_zones: list,
    reduced_zone_annual_cost: dict,
    config: dict = None,
) -> dict:
    """Scenario A('현재처럼 zone당 인력 고정 운영', 4개 zone 전부) vs
    Scenario B('위험도 기반 우선순위 재배치': 우선순위 zone은 A와 동일 수준 유지, 나머지
    zone은 상시인력 대신 축소 운영) 비교.

    Args:
        priority_zones: 우선순위 유지 대상 zone 목록(예: risk_score 상위 N개,
            data_loader.filter_priority_zones가 고르는 zone과 동일하게 맞출 것).
        reduced_zone_annual_cost: {zone: 축소 운영 연간비용(원)} - 우선순위에서 밀린
            zone에 대해 호출자가 계산한 값을 그대로 받는다(예: OR-Tools 라운드 비용 x
            연간 점검 횟수 - generate_recommendation.py 참고). 이 함수는 그 값이 어떻게
            나왔는지 모르고 합산만 하므로, 계산 근거는 호출부에서 반드시 명시해야 한다.

    Returns dict with scenario_a/b 총비용, per-zone 내역, 절감률, 신뢰도 note.
    """
    if config is None:
        config = CONFIG
    all_zones = list(ZONE_PERSONNEL_ESTIMATE.keys())
    scenario_a = compute_fixed_operation_baseline(all_zones, config)

    scenario_b_rows = []
    for zone in all_zones:
        if zone in priority_zones:
            row = compute_zone_annual_total_cost(zone, config)
            row["scenario_b_treatment"] = "우선순위 유지(Scenario A와 동일 수준)"
        else:
            if zone not in reduced_zone_annual_cost:
                raise ValueError(f"{zone}의 reduced_zone_annual_cost가 없습니다")
            reduced = reduced_zone_annual_cost[zone]
            row = {
                "zone": zone,
                "labor_won": None,
                "equipment_disposal_won": None,
                "total_won": round(reduced),
                "confidence": ZONE_DATA_CONFIDENCE[zone],
                "scenario_b_treatment": "우선순위 하위 - 상시인력 대신 축소 운영(가정, 계산 근거는 호출부 참고)",
            }
        scenario_b_rows.append(row)

    scenario_b_total = sum(r["total_won"] for r in scenario_b_rows)
    savings_won = scenario_a["total_won"] - scenario_b_total
    savings_pct = (savings_won / scenario_a["total_won"] * 100) if scenario_a["total_won"] else 0.0

    return {
        "scenario_a_total_won": scenario_a["total_won"],
        "scenario_a_per_zone": scenario_a["per_zone"],
        "scenario_b_total_won": scenario_b_total,
        "scenario_b_per_zone": scenario_b_rows,
        "savings_won": savings_won,
        "savings_pct": round(savings_pct, 1),
        "note": (
            "⚠️ 4개 zone 중 차귀도(한경면)만 완전 실측이고, 김녕리(구좌읍)는 인력만 실측+비용단가는 "
            "한경면과 공유하는 하이브리드입니다. 나머지 2개 zone(사계리·위미)은 정보목록 건수 proxy로 "
            "추정한 인력규모 기반 시뮬레이션입니다 - 현재 2/4 zone만 실측(또는 하이브리드) 반영됨. "
            "실측 회신이 추가로 도착하면 config.ZONE_PERSONNEL_ESTIMATE의 해당 zone 값을 교체하고 "
            "재실행하면 됩니다."
        ),
    }


def split_reallocation_savings_by_confidence(reallocation_result: dict) -> dict:
    """compare_priority_reallocation() 결과를 zone 데이터 신뢰도(실측/하이브리드/추정)
    기준으로 나눠 절감률을 분리 계산.

    "35.3%"라는 합산 절감률 하나만 보면 실측(한경면)·하이브리드(김녕리)·추정(2개 zone)이
    얼마나 섞여 있는지 알 수 없다. 이 함수는 네 가지를 함께 반환한다:
      - "measured": 한경면(차귀도, 완전 실측)만 놓고 봤을 때의 절감률
      - "hybrid": 김녕리(구좌읍, 인력은 실측이지만 비용단가는 한경면과 공유하는 가정)만
        놓고 봤을 때의 절감률 - measured에 합치지 않는다. 인력 규모는 실측이어도
        비용단가 자체가 독립 검증되지 않았으므로 완전한 실측과 같은 신뢰도로 취급하면
        안 되기 때문이다.
      - "estimated": 나머지 zone(사계리·위미, 순수 추정) 합산 절감률
      - "combined": 4개 zone 전체 합산 절감률 (reallocation_result의 기존 값과 동일)

    ⚠️ 차귀도가 우선순위 상위 zone으로 분류돼 Scenario A와 B에서 동일한 비용을
    유지하는 구성이라면(즉 축소 운영 대상이 아니라면), "measured" 절감률은 0%로
    나온다 - 이는 계산 오류가 아니라, 이번 시나리오에서 모델링된 절감이 전부
    추정/하이브리드 zone에서만 발생하고 완전 실측 zone에는 변화가 없다는 사실을
    그대로 보여주는 것이다. 이 사실 자체가 중요한 정보이므로 리포트에서 숨기지 말 것.

    ⚠️ tier 분류는 ZONE_DATA_CONFIDENCE 문자열을 파싱하지 않고 config.ZONE_LABOR_COST_TIER를
    그대로 쓴다. 사계리·위미도 이제 라벨 문자열에 "실측"과 "추정"이 둘 다 들어있지만
    ("톤수만" 실측) - 인력운영 비용 계산과 무관한 톤수 얘기라, 여기서는 여전히 "estimated"로
    남아야 한다(config.py의 ZONE_LABOR_COST_TIER 주석 참고). 문자열 파싱에 의존하면 이
    구분이 깨진다.
    """
    a_by_zone = {r["zone"]: r["total_won"] for r in reallocation_result["scenario_a_per_zone"]}
    b_by_zone = {r["zone"]: r["total_won"] for r in reallocation_result["scenario_b_per_zone"]}

    measured_zones = [z for z, t in ZONE_LABOR_COST_TIER.items() if t == "measured"]
    hybrid_zones = [z for z, t in ZONE_LABOR_COST_TIER.items() if t == "hybrid"]
    estimated_zones = [z for z, t in ZONE_LABOR_COST_TIER.items() if t == "estimated"]

    def _bucket(zones: list) -> dict:
        a_total = sum(a_by_zone[z] for z in zones)
        b_total = sum(b_by_zone[z] for z in zones)
        savings = a_total - b_total
        pct = (savings / a_total * 100) if a_total else 0.0
        return {
            "zones": zones,
            "scenario_a_won": a_total,
            "scenario_b_won": b_total,
            "savings_won": savings,
            "savings_pct": round(pct, 1),
        }

    estimated_bucket = _bucket(estimated_zones)
    estimated_bucket["note"] = (
        "⚠️ 위미 proxy 인력이 김녕리 실측과 유사하나 실측 톤수는 24%에 불과 — "
        "99.3%/₩459.6M은 비검증, 벤치마크 민감도상 90%+ 범위만 신뢰 가능"
    )

    return {
        "measured": _bucket(measured_zones),
        "hybrid": _bucket(hybrid_zones),
        "estimated": estimated_bucket,
        "combined": {
            "zones": measured_zones + hybrid_zones + estimated_zones,
            "scenario_a_won": reallocation_result["scenario_a_total_won"],
            "scenario_b_won": reallocation_result["scenario_b_total_won"],
            "savings_won": reallocation_result["savings_won"],
            "savings_pct": reallocation_result["savings_pct"],
        },
    }


# ============================================================
# 인력 proxy 추정치 vs 실측 톤수 교차검증 (신규, 2026-07-16)
# ============================================================
# ⚠️ ZONE_PERSONNEL_ESTIMATE의 proxy 부분(사계리·위미, "정보목록 건수" 비율)은
# 애초부터 "검증되지 않은 가정"으로 명시돼 있었다(config.py 0-3절, docs/decisions.md
# 참고) - "정보목록 건수가 많을수록 인력 투입도 비례할 것"이라는 가정에 의존하는데,
# 이 가정 자체를 검증할 실측 톤수가 그동안 없었다. 이번에 사계리·위미의 실측 톤수
# (config.SAGYE_ACTUAL_TONNAGE/WIMI_ACTUAL_TONNAGE)가 처음 확보되면서, 인력이 이미
# 실측된 두 zone(한경면·김녕리)의 "톤/인" 생산성과 비교해 이 proxy가 그럴듯한 값을
# 내는지 처음으로 교차검증할 수 있게 됐다. 인력운영 절감 시나리오(compare_priority_
# reallocation)의 Scenario A는 ZONE_PERSONNEL_ESTIMATE에 정비례하므로, 이 proxy가
# 과대추정이면 그만큼 Scenario A도 과대추정되고, 결과적으로 재배치 절감률도 부풀려진다.


def compute_personnel_tonnage_sanity_check(years: tuple = (2024, 2025)) -> dict:
    """zone별 (인력 규모, 같은 연도 구간 평균 실측 톤수, 톤/인)을 나란히 계산.

    한경면·김녕리는 인력이 실측이라 "톤/인"이 그 zone의 실제 생산성 그대로다.
    사계리·위미는 인력이 proxy 추정치라 "톤/인"은 검증 대상이다 - 실측 두 zone의
    생산성 범위(한경면 vs 김녕리, 서로 3배 이상 차이) 안에 들어오는지, 아니면
    크게 벗어나는지가 proxy 신뢰도의 1차 신호다.

    ⚠️ 김녕리·한경면 톤수 원본(jejusi_trend 모듈, data/raw/jejusi/)이 없는 환경에서는
    해당 zone의 avg_tonnage/tons_per_person을 None으로 둔다 - 값을 지어내지 않는다."""
    try:
        from src.optimization.jejusi_trend import load_myeon_monthly, MONTH_COLS

        jejusi_df = load_myeon_monthly()
    except FileNotFoundError:
        jejusi_df = None

    def _avg_jejusi_tonnage(myeon: str):
        if jejusi_df is None:
            return None
        rows = jejusi_df[(jejusi_df["읍면동"] == myeon) & (jejusi_df["연도"].isin(years))]
        yearly = rows.set_index("연도")[MONTH_COLS].sum(axis=1, skipna=True)
        return float(yearly.mean()) if len(yearly) else None

    def _avg_seogwipo_tonnage(monthly_tonnage: dict):
        totals = [
            sum(v for v in monthly_tonnage.get(y, {}).values() if v is not None)
            for y in years
            if monthly_tonnage.get(y)
        ]
        return sum(totals) / len(totals) if totals else None

    tonnage_by_zone = {
        "제주 차귀도": _avg_jejusi_tonnage("한경"),
        "제주 김녕리": _avg_jejusi_tonnage("구좌"),
        "제주 사계리": _avg_seogwipo_tonnage(SAGYE_ACTUAL_TONNAGE),
        "제주 위미": _avg_seogwipo_tonnage(WIMI_ACTUAL_TONNAGE),
    }

    rows = {}
    for zone, personnel in ZONE_PERSONNEL_ESTIMATE.items():
        tonnage = tonnage_by_zone[zone]
        rows[zone] = {
            "personnel": personnel,
            "personnel_measured": ZONE_LABOR_COST_TIER[zone] in ("measured", "hybrid"),
            "avg_tonnage": round(tonnage, 1) if tonnage is not None else None,
            "tons_per_person": round(tonnage / personnel, 2) if tonnage is not None else None,
            "years_used": list(years),
        }
    return rows


def estimate_alternative_personnel_scenarios(sanity_check: dict = None, config: dict = None) -> dict:
    """proxy 추정 zone(사계리·위미)의 인력 규모를, 실측 인력이 있는 두 zone(한경면·김녕리)
    각각의 "톤/인" 생산성을 그대로 적용했다면 얼마가 나왔을지 역산 - 현재 proxy가
    두 실측 zone의 생산성 범위 안에서 어느 쯤에 있는지, 벗어난다면 얼마나 벗어나는지
    보여주는 민감도 체크.

    ⚠️ 이 대안 추정치가 "정답"이라는 뜻이 아니다 - 사계리·위미가 한경면·김녕리 둘 중
    어느 쪽과 더 비슷한 생산성을 가질지 알 방법이 없다(지형·접근성·운영 방식이 다
    다르다). 다만 실측 두 zone의 생산성이 이미 3배 이상 차이 나는데(한경면 10.1톤/인
    vs 김녕리 33.4톤/인), 현재 proxy 인력 추정치가 그 범위를 얼마나 벗어나는지는
    "이 정도로 벗어나면 의심해볼 만하다"는 신호로 쓸 수 있다.

    비용은 인력 규모에 정비례하므로(compute_zone_annual_labor_cost/
    compute_zone_annual_equipment_disposal_cost 둘 다 ZONE_PERSONNEL_ESTIMATE 비율에
    선형), Scenario A 비용도 인력 비율만큼 그대로 스케일링해서 재계산한다."""
    if config is None:
        config = CONFIG
    if sanity_check is None:
        sanity_check = compute_personnel_tonnage_sanity_check()

    benchmarks = {
        zone: row["tons_per_person"]
        for zone, row in sanity_check.items()
        if row["personnel_measured"] and row["tons_per_person"] is not None
    }

    result = {}
    for zone, row in sanity_check.items():
        if row["personnel_measured"] or row["avg_tonnage"] is None:
            continue  # 실측 zone은 대안 추정 대상이 아님
        current_personnel = row["personnel"]
        current_total = compute_zone_annual_total_cost(zone, config)["total_won"]
        alt = {}
        for bench_zone, tons_per_person in benchmarks.items():
            alt_personnel = row["avg_tonnage"] / tons_per_person
            scale = alt_personnel / current_personnel
            alt_total = current_total * scale
            alt["vs_" + bench_zone] = {
                "benchmark_tons_per_person": tons_per_person,
                "alt_personnel": round(alt_personnel, 1),
                "alt_scenario_a_won": round(alt_total),
                "ratio_current_to_alt": round(current_personnel / alt_personnel, 2),
            }
        result[zone] = {
            "current_personnel": current_personnel,
            "current_scenario_a_won": current_total,
            "avg_tonnage": row["avg_tonnage"],
            "alternatives": alt,
        }
    return result
