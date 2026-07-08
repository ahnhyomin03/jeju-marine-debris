"""
비최적화 baseline 비용 계산 - "지금 방식이면 비용이 얼마나 드는가"를 근사해서
OR-Tools 최적화 결과와 절감률을 비교하기 위한 모듈.

⚠️ 진짜 baseline(현재 실제 운영 비용)은 정보공개청구 6번(예산) 회신이 와야
알 수 있음. 그때까지는 "zone별로 세그먼트를 순서대로(또는 거리순으로)
그냥 다 도는" 단순 순회를 baseline으로 가정해서 상대적 절감률만 참고용으로
보여준다. 회신이 도착하면 compare_to_baseline()에 real_budget_won을 넘겨서
가정치 baseline 대신 실측 예산을 바로 쓸 수 있게 분리해뒀다.
"""

import sys
import os
from typing import Optional

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.optimization.config import CONFIG  # noqa: E402
from src.optimization.route_optimizer import build_distance_matrix_km  # noqa: E402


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
    labor_cost = config["workers_per_vehicle"] * config["daily_wage_per_worker"] * config["objective_weight_labor"]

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
            "나머지는 다음 라운드로 보류하기 때문) - 커버리지 차이를 감안해서 비교할 것"
        ),
    }
