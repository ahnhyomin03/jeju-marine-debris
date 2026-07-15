"""
메인 실행 스크립트 - 데이터 로드 -> 우선순위 필터링 -> VRP 최적화(다중 라운드) ->
baseline 비교 -> 지도 시각화까지 end-to-end로 돌린다.

실행: python -m src.optimization.run_optimization
(ortools/folium은 전역 anaconda 환경과 바이너리 충돌이 있어 반드시 프로젝트
전용 venv에서 실행할 것 - README_optimization.md 참고)
"""

import sys
import os
from pathlib import Path

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.optimization.config import CONFIG, describe_provisional_fields  # noqa: E402
from src.optimization.data_loader import (  # noqa: E402
    load_segments_or_dummy,
    filter_priority_zones,
    add_estimated_demand,
)
from src.optimization.route_optimizer import build_nodes, solve_vrp  # noqa: E402
from src.optimization.baseline import compare_to_baseline  # noqa: E402
from src.optimization.visualize import plot_routes_folium  # noqa: E402
from src.optimization.sensitivity import run_sensitivity_analysis, save_sensitivity_outputs  # noqa: E402

MAX_ROUNDS = 3          # 하루(1라운드)에 다 못 도는 세그먼트를 몇 라운드(일)까지 더 시도해볼지
TIME_LIMIT_SEC = 20     # 라운드별 OR-Tools 탐색 시간 제한(초)
BASELINE_METHOD = "sequential"  # "sequential" | "nearest_neighbor"
OUTPUT_DIR = Path("data/processed/optimization")
MAP_OUTPUT = Path("docs/images/optimized_routes.html")
SENSITIVITY_CSV = Path("outputs/sensitivity_analysis.csv")
SENSITIVITY_MD = Path("docs/sensitivity_analysis.md")


def run_multi_round(segments_with_demand: pd.DataFrame, config: dict, max_rounds: int = MAX_ROUNDS,
                     time_limit_sec: int = TIME_LIMIT_SEC) -> list:
    """하루 제약(max_route_duration_min, vehicle_capacity_kg) 안에 다 못 도는 세그먼트를
    다음 라운드(=다음날)로 넘겨서 최대 max_rounds번까지 반복. 각 라운드가 "하루치 운영"에
    해당한다."""
    remaining = segments_with_demand.copy()
    round_results = []

    for round_num in range(1, max_rounds + 1):
        nodes = build_nodes(remaining, config["depot_location"])
        result = solve_vrp(nodes, config, time_limit_sec=time_limit_sec)
        result["round"] = round_num
        result["nodes"] = nodes
        round_results.append(result)

        print(
            f"  [라운드 {round_num}] 커버 {result['num_covered']}/{result['num_total']}, "
            f"거리 {result['total_distance_km']}km, 비용 {result['total_cost_won']:,}원, "
            f"보류 {len(result['dropped_segment_ids'])}건"
        )

        if not result["dropped_segment_ids"]:
            break
        remaining = remaining[remaining["segment_id"].isin(result["dropped_segment_ids"])].reset_index(drop=True)

    return round_results


def summarize_rounds(round_results: list, num_total_filtered: int) -> dict:
    total_cost = sum(r["total_cost_won"] for r in round_results)
    total_distance = sum(r["total_distance_km"] for r in round_results)
    total_covered = sum(r["num_covered"] for r in round_results)
    last_dropped = len(round_results[-1]["dropped_segment_ids"]) if round_results else 0

    fully_covered = last_dropped == 0
    if fully_covered:
        days_note = f"{len(round_results)}일(라운드)에 전부 처리 완료"
    else:
        avg_per_round = total_covered / len(round_results) if round_results else 0
        est_extra_days = int(-(-last_dropped // avg_per_round)) if avg_per_round > 0 else None
        days_note = (
            f"{len(round_results)}일(라운드) 실행 후에도 {last_dropped}건 남음 - "
            + (f"라운드당 평균 처리량 기준 약 {est_extra_days}일 추가 필요(거친 근사치)"
               if est_extra_days is not None else "추가 소요일수 추정 불가")
        )

    return {
        "num_rounds_run": len(round_results),
        "fully_covered": fully_covered,
        "total_cost_won": total_cost,
        "total_distance_km": round(total_distance, 2),
        "total_covered": total_covered,
        "num_total_filtered": num_total_filtered,
        "days_note": days_note,
    }


def main() -> None:
    describe_provisional_fields()

    print("\n" + "=" * 60)
    print("[1/6] 세그먼트 데이터 로드")
    print("=" * 60)
    segments = load_segments_or_dummy()
    print(f"전체 세그먼트: {len(segments)}개")

    print("\n" + "=" * 60)
    print("[2/6] 우선순위 필터링 + 예상 수거량 추정")
    print("=" * 60)
    top = filter_priority_zones(segments, CONFIG["priority_zone_count"])
    top = add_estimated_demand(top)

    print("\n" + "=" * 60)
    print("[3/6] VRP 최적화 (다중 라운드)")
    print("=" * 60)
    round_results = run_multi_round(top, CONFIG)
    summary = summarize_rounds(round_results, len(top))

    print("\n" + "=" * 60)
    print("[4/6] baseline(비최적화) 대비 절감률 비교 - 라운드 1 기준")
    print("=" * 60)
    first_round = round_results[0]
    cmp = compare_to_baseline(first_round, first_round["nodes"], CONFIG, baseline_method=BASELINE_METHOD)
    print(f"baseline 기준: {cmp['baseline_source']}")
    print(f"  baseline: 거리 {cmp['baseline_distance_km']}km, 비용 {cmp['baseline_cost_won']:,}원, "
          f"커버 {cmp['baseline_num_covered']}건")
    print(f"  optimized: 거리 {cmp['optimized_distance_km']}km, 비용 {cmp['optimized_cost_won']:,}원, "
          f"커버 {cmp['optimized_num_covered']}건")
    print(f"  절감률: 비용 {cmp['savings_pct']}%, 거리 {cmp['distance_savings_pct']}%")
    print(f"  참고: {cmp['note']}")

    print("\n" + "=" * 60)
    print("[5/6] 지도 시각화 (라운드 1)")
    print("=" * 60)
    plot_routes_folium(first_round, first_round["nodes"], output_path=str(MAP_OUTPUT))

    print("\n" + "=" * 60)
    print("[6/6] 세그먼트당 수거시간 민감도 분석 (OR-Tools 재실행 없이, 라운드 1 경로 기준)")
    print("=" * 60)
    sensitivity_df = run_sensitivity_analysis(top, first_round, CONFIG)
    save_sensitivity_outputs(sensitivity_df, CONFIG, csv_path=str(SENSITIVITY_CSV), md_path=str(SENSITIVITY_MD))

    print("\n" + "=" * 60)
    print("전체 요약")
    print("=" * 60)
    print(f"  실행 라운드(일) 수: {summary['num_rounds_run']}")
    print(f"  총 비용: {summary['total_cost_won']:,}원 (전 라운드 합산)")
    print(f"  총 이동거리: {summary['total_distance_km']}km")
    print(f"  커버된 세그먼트: {summary['total_covered']}/{summary['num_total_filtered']} "
          f"(우선순위 필터링 후 대상 기준, 전체 {len(segments)}개 중 필터링됨)")
    print(f"  {summary['days_note']}")
    print(f"\n⚠️  위 비용·시간·절감률은 전부 잠정 파라미터 기준입니다. "
          f"정보공개청구 회신 도착 시 config.py 교체 후 재실행하세요 (README_optimization.md 참고)")

    _save_route_csv(round_results)


def _save_route_csv(round_results: list) -> None:
    rows = []
    for result in round_results:
        for route in result["routes"]:
            if not route["vehicle_used"]:
                continue
            for order, seg_id in enumerate(route["segment_ids"]):
                rows.append(
                    {
                        "round": result["round"],
                        "vehicle_id": route["vehicle_id"],
                        "depot_zone": route["depot_zone"],
                        "visit_order": order,
                        "segment_id": seg_id,
                    }
                )
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / "optimized_routes.csv"
    pd.DataFrame(rows).to_csv(out_path, index=False, encoding="utf-8-sig")
    print(f"\n→ {out_path} 저장 완료 (라운드별 방문 순서 상세)")


if __name__ == "__main__":
    main()
