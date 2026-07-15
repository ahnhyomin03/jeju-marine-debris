"""
세그먼트당 수거시간(collection_time_per_segment_min) 민감도 분석.

⚠️ 설계 원칙: 시나리오(10/15/20/25분)마다 OR-Tools를 다시 돌리지 않는다.
이미 계산된 최적 경로(run_optimization.py의 라운드 1 결과) 하나에서 zone별
"세그먼트당 평균 이동시간"을 역산해두고, 그 값은 고정한 채 세그먼트당
수거시간만 바꿔가며 총 소요시간/일수/필요 차량대수를 analytic하게
재계산한다. 이동시간은 경로의 공간적 배치(=OR-Tools가 이미 최적화한 결과)에서
나온 값이라 재최적화 없이도 합리적인 근사치가 된다.

재사용성: calculate_days_needed()/calculate_required_vehicles()는 이 파일의
나머지 로직과 독립적인 순수 함수라, 정보공개청구 회신으로 차량 대수·적재용량·
작업시간 등 실측치가 오면 그 값을 그대로 인자로 넘겨서 동일하게 재계산할 수 있다.
"""

import sys
import os
import math
from pathlib import Path
from typing import Optional

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.optimization.config import CONFIG  # noqa: E402

SEGMENT_TIME_OPTIONS_MIN = [10, 15, 20, 25]
TARGET_DAYS = 3
FALLBACK_TRAVEL_MIN_PER_SEGMENT = 5.0  # round-1 결과에 zone 데이터가 없을 때만 쓰는 최후 근사치


def calculate_days_needed(
    total_segments: int,
    segment_time_min: float,
    travel_min_per_segment: float,
    vehicles_per_zone: int = 1,
    max_route_duration_min: Optional[float] = None,
) -> int:
    """total_segments개 세그먼트를 처리하는 데 필요한 총 소요일수(라운드 수).

    total_time_min = total_segments * (segment_time_min + travel_min_per_segment)
    daily_capacity_min = vehicles_per_zone * max_route_duration_min
    days = ceil(total_time_min / daily_capacity_min)

    실측 데이터 도착 시: vehicles_per_zone, max_route_duration_min 자리에
    실측치를 그대로 넣으면 됨(이 함수 자체는 잠정치에 의존하지 않음).
    """
    if max_route_duration_min is None:
        max_route_duration_min = CONFIG["max_route_duration_min"]

    total_time_min = total_segments * (segment_time_min + travel_min_per_segment)
    daily_capacity_min = vehicles_per_zone * max_route_duration_min
    if daily_capacity_min <= 0:
        raise ValueError("vehicles_per_zone * max_route_duration_min은 0보다 커야 합니다")

    return math.ceil(total_time_min / daily_capacity_min)


def calculate_required_vehicles(
    total_segments: int,
    segment_time_min: float,
    travel_min_per_segment: float,
    target_days: int,
    max_route_duration_min: Optional[float] = None,
) -> int:
    """target_days일 안에 total_segments개를 전부 처리하려면 zone당 차량이 몇 대
    필요한지 역산. 반드시 math.ceil로 올림(예: 3.2대 -> 4대) - 차량은 정수 단위로만
    투입 가능한 현실적 운영 제약을 반영."""
    if max_route_duration_min is None:
        max_route_duration_min = CONFIG["max_route_duration_min"]
    if target_days <= 0:
        raise ValueError("target_days는 0보다 커야 합니다")

    total_time_min = total_segments * (segment_time_min + travel_min_per_segment)
    daily_capacity_needed_min = total_time_min / target_days

    return math.ceil(daily_capacity_needed_min / max_route_duration_min)


def extract_travel_profile(round_result: dict, base_segment_time_min: float) -> dict:
    """이미 계산된 최적 경로(라운드 1)에서 zone별 '세그먼트당 평균 이동시간(분)'을 역산.

    route['time_min']은 이동시간+수거시간(서비스타임) 합산 누적값이므로,
    거기서 (방문 세그먼트 수 * 그때 사용한 수거시간)을 빼면 순수 이동시간만 남는다.
    이 이동시간은 OR-Tools가 이미 최적화해둔 경로의 결과이므로, 시나리오별로
    수거시간만 바꿔서 재사용해도(재최적화 없이) 합리적인 근사치가 된다.
    """
    profile = {}
    for route in round_result["routes"]:
        if not route["vehicle_used"] or route["num_segments"] == 0:
            continue
        travel_min_total = route["time_min"] - route["num_segments"] * base_segment_time_min
        travel_min_total = max(travel_min_total, 0.0)  # 방어적 clip(라운딩 오차로 음수 방지)
        profile[route["depot_zone"]] = travel_min_total / route["num_segments"]

    return profile


def run_sensitivity_analysis(
    priority_segments: pd.DataFrame,
    round_result: dict,
    config: dict = None,
    segment_time_options=None,
    target_days: int = TARGET_DAYS,
) -> pd.DataFrame:
    """zone별 + 세그먼트당 수거시간 시나리오별 총 소요일수/필요 차량대수 표.

    priority_segments: 이번 라운드 우선순위 대상 전체(zone별 목표 세그먼트 수 계산용,
        예: filter_priority_zones() 결과 860개 - 라운드 1에서 실제 방문한 것만이 아니라
        "이번 우선순위 라운드에서 궁극적으로 다 처리해야 할 전체 목표"를 기준으로 함).
    round_result: 이미 계산된 최적 경로(예: run_multi_round()의 라운드 1 결과) -
        여기서 zone별 이동시간 프로파일만 추출하고, OR-Tools는 다시 돌리지 않음.
    """
    if config is None:
        config = CONFIG
    if segment_time_options is None:
        segment_time_options = SEGMENT_TIME_OPTIONS_MIN

    base_segment_time_min = config["collection_time_per_segment_min"]
    max_route_duration_min = config["max_route_duration_min"]

    travel_profile = extract_travel_profile(round_result, base_segment_time_min)
    if not travel_profile:
        print("⚠️  라운드 1 결과에서 이동시간 프로파일을 추출하지 못해 "
              f"전 zone에 fallback 값({FALLBACK_TRAVEL_MIN_PER_SEGMENT}분/세그먼트)을 사용합니다")
    fallback_avg = (
        sum(travel_profile.values()) / len(travel_profile) if travel_profile else FALLBACK_TRAVEL_MIN_PER_SEGMENT
    )

    zone_counts = priority_segments["zone"].value_counts()

    rows = []
    for segment_time_min in segment_time_options:
        for zone, total_segments in zone_counts.items():
            travel_per_seg = travel_profile.get(zone, fallback_avg)
            days_1v = calculate_days_needed(
                total_segments, segment_time_min, travel_per_seg,
                vehicles_per_zone=1, max_route_duration_min=max_route_duration_min,
            )
            vehicles_for_target = calculate_required_vehicles(
                total_segments, segment_time_min, travel_per_seg,
                target_days=target_days, max_route_duration_min=max_route_duration_min,
            )
            rows.append(
                {
                    "zone": zone,
                    "segment_time_min": segment_time_min,
                    "total_target_segments": int(total_segments),
                    "travel_min_per_segment": round(travel_per_seg, 2),
                    "days_needed_1_vehicle": days_1v,
                    f"vehicles_needed_for_{target_days}_days": vehicles_for_target,
                }
            )

        # 병목(전체) 행 - 모든 zone이 각자 차량으로 병렬 운영되므로 전체 완료일수는
        # zone 중 가장 오래 걸리는 쪽이 결정. 필요 차량대수는 zone별 합산(전체 투입 대수).
        zone_rows_this_scenario = [r for r in rows if r["segment_time_min"] == segment_time_min]
        rows.append(
            {
                "zone": "전체(병목 zone 기준)",
                "segment_time_min": segment_time_min,
                "total_target_segments": int(zone_counts.sum()),
                "travel_min_per_segment": None,
                "days_needed_1_vehicle": max(r["days_needed_1_vehicle"] for r in zone_rows_this_scenario),
                f"vehicles_needed_for_{target_days}_days": sum(
                    r[f"vehicles_needed_for_{target_days}_days"] for r in zone_rows_this_scenario
                ),
            }
        )

    return pd.DataFrame(rows)


def _to_markdown_table(df: pd.DataFrame) -> str:
    cols = df.columns.tolist()
    header = "| " + " | ".join(cols) + " |"
    sep = "|" + "|".join(["---"] * len(cols)) + "|"
    lines = [header, sep]
    for _, row in df.iterrows():
        cells = ["" if pd.isna(v) else str(v) for v in row]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def save_sensitivity_outputs(
    df: pd.DataFrame,
    config: dict,
    csv_path: str = "outputs/sensitivity_analysis.csv",
    md_path: str = "docs/sensitivity_analysis.md",
    target_days: int = TARGET_DAYS,
) -> None:
    csv_path = Path(csv_path)
    md_path = Path(md_path)
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.parent.mkdir(parents=True, exist_ok=True)

    df.to_csv(csv_path, index=False, encoding="utf-8-sig")
    print(f"→ {csv_path} 저장 완료")

    baseline_row = df[(df["zone"] == "전체(병목 zone 기준)") & (df["segment_time_min"] == config["collection_time_per_segment_min"])]
    baseline_days = int(baseline_row["days_needed_1_vehicle"].iloc[0]) if len(baseline_row) else None
    vehicle_col = f"vehicles_needed_for_{target_days}_days"

    fastest = df[(df["zone"] == "전체(병목 zone 기준)")].sort_values("segment_time_min")
    min_time_row = fastest.iloc[0]
    max_time_row = fastest.iloc[-1]

    total_vehicles_at_base = None
    if len(baseline_row):
        total_vehicles_at_base = int(baseline_row[vehicle_col].iloc[0])
    num_active_zones = df.loc[df["zone"] != "전체(병목 zone 기준)", "zone"].nunique()

    md_lines = [
        "# 세그먼트당 수거시간 민감도 분석",
        "",
        "⚠️ **이 문서의 모든 수치는 잠정 파라미터 기반 시뮬레이션 결과입니다.** "
        "차량 대수·적재용량·인건비 등 실측 운영 데이터는 정보공개청구 회신 대기 중이며 "
        "(`jeju_final_action_list.md` 참고), 회신 도착 시 `src/optimization/config.py`의 "
        "해당 값을 교체하고 `calculate_days_needed()`/`calculate_required_vehicles()`를 "
        "다시 호출하면 동일한 방식으로 재계산됩니다(코드 수정 불필요).",
        "",
        "## 방법",
        "",
        "시나리오(세그먼트당 수거시간 10/15/20/25분)마다 OR-Tools를 다시 최적화하지 "
        "**않았습니다.** 대신 이미 계산된 최적 경로(현재 우선순위 zone 필터 기준 "
        f"`priority_zone_count={config['priority_zone_count']}`, 라운드 1 결과) 하나에서 "
        "zone별 '세그먼트당 평균 이동시간'을 역산해 고정값으로 두고, 세그먼트당 수거시간만 "
        "바꿔가며 총 소요시간·소요일수·필요 차량대수를 계산했습니다 "
        "(`src/optimization/sensitivity.py`의 `extract_travel_profile()` 참고).",
        "",
        "## 결과",
        "",
        _to_markdown_table(df),
        "",
        "## 해석",
        "",
    ]

    if baseline_days is not None:
        extra_vehicles = total_vehicles_at_base - num_active_zones if total_vehicles_at_base else None
        md_lines.append(
            f"- **현재 잠정치(세그먼트당 {config['collection_time_per_segment_min']}분) 기준**: "
            f"우선순위 대상 전체를 처리하는 데 zone당 차량 1대로는 약 **{baseline_days}일**이 걸립니다. "
            f"3일 이내 처리를 목표로 하면 이번 라운드 대상 zone {num_active_zones}곳에 걸쳐 차량이 총 "
            f"**{total_vehicles_at_base}대** 필요합니다 (현재 가정: 대상 zone당 1대씩 총 "
            f"{num_active_zones}대 -> {extra_vehicles}대 증차 필요, `priority_zone_count`로 "
            "대상 zone 수를 바꾸면 이 비교도 같이 바뀝니다)."
        )
    md_lines.append(
        f"- **세그먼트당 수거시간이 늘어날수록 소요일수는 선형에 가깝게 증가합니다** "
        f"({min_time_row['segment_time_min']}분 -> {int(min_time_row['days_needed_1_vehicle'])}일, "
        f"{max_time_row['segment_time_min']}분 -> {int(max_time_row['days_needed_1_vehicle'])}일, "
        "병목 zone 기준). 이동시간은 세그먼트 수에 비례해 고정으로 반영되고 수거시간만 "
        "늘어나는 구조라, 실제로도 세그먼트당 작업이 오래 걸릴수록 총 소요일수에 거의 "
        "1:1로 반영됩니다 - 즉 인건비 단가보다 '세그먼트당 실제 작업시간'을 정확히 "
        "아는 게 소요일수 추정 정확도에 더 크게 기여합니다."
    )
    md_lines.append(
        "- **차량 증차 여부는 예산(청구6 회신) 없이는 결론 낼 수 없습니다.** 이 표의 "
        "'필요 차량대수'는 순수하게 시간 제약만으로 역산한 값이라, 실제로 몇 대를 더 "
        "투입할지는 증차 비용(구매/임차+인건비) 대비 절감 효과를 함께 봐야 합니다 - "
        "예산 데이터가 오면 이 표의 `vehicles_needed_for_3_days` 컬럼을 그대로 비용 "
        "환산에 연결할 수 있도록 설계해뒀습니다."
    )
    md_lines.append(
        "- 이동시간(`travel_min_per_segment`)은 zone마다 다르게 나오는데, 이는 실제 "
        "거리 차이라기보다 라운드 1에서 OR-Tools가 실제로 방문한 세그먼트 수(표본 크기)에 "
        "따라 추정 정밀도가 달라지기 때문일 수 있습니다 - 표본이 작을수록(예: 라운드 1에서 "
        "몇 개 못 간 zone) 이 값의 신뢰도가 낮습니다."
    )

    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print(f"→ {md_path} 저장 완료")
