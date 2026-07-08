"""
OR-Tools 기반 multi-depot CVRPTW(용량+근무시간 제약) 모델.

노드 구성: [depot_0, depot_1, ..., depot_K-1, segment_0, segment_1, ...]
  - depot 개수는 config.PROVISIONAL_DEPOTS 길이(현재 4, zone당 1개)를 그대로 씀.
    나중에 단일 depot으로 바꾸려면 config.py의 PROVISIONAL_DEPOTS를 1개짜리
    dict로 바꾸기만 하면 됨(이 파일은 depot 개수를 하드코딩하지 않음).
  - 차량(vehicle)은 depot에 라운드로빈 배정(차량 수와 depot 수가 같으면
    1:1 배정 - 현재 기본값이 이 경우).

제약:
  - 용량(capacity): 세그먼트별 demand_kg 합이 vehicle_capacity_kg를 못 넘음.
  - 근무시간(time): 이동시간(거리/평균속도) + 세그먼트별 수거 소요시간 합이
    max_route_duration_min을 못 넘음.
  - 전부 다 못 도는 경우 강제 실패 대신 AddDisjunction으로 "보류"를 허용하고,
    risk_score가 높을수록 보류 페널티를 크게 줘서 우선순위 높은 곳부터 채택.

목적함수: 거리비용(연료비) + 인건비(차량 가동 시 고정비) - 가중치는
config.ADDITIONAL_PARAMS의 objective_weight_*로 조절 가능.
"""

import sys
import os
import math
from typing import Dict, List

import pandas as pd
from ortools.constraint_solver import pywrapcp, routing_enums_pb2

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.optimization.config import CONFIG  # noqa: E402

EARTH_RADIUS_KM = 6371.0
DIST_SCALE = 1000  # km -> m 단위 정수로 변환(OR-Tools 콜백은 정수 반환 필요)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def build_nodes(segments: pd.DataFrame, depots: Dict[str, tuple] = None) -> pd.DataFrame:
    """depot 노드 + 세그먼트 노드를 하나의 테이블로 합침. depot이 앞쪽 인덱스를 차지."""
    if depots is None:
        depots = CONFIG["depot_location"]

    depot_rows = [
        {"node_id": f"DEPOT_{zone}", "zone": zone, "lat": lat, "lon": lon,
         "risk_score": 0.0, "demand_kg": 0.0, "is_depot": True}
        for zone, (lat, lon) in depots.items()
    ]
    seg_rows = segments.copy()
    seg_rows["node_id"] = seg_rows["segment_id"]
    seg_rows["is_depot"] = False
    if "demand_kg" not in seg_rows.columns:
        raise ValueError("segments에 demand_kg 컬럼이 없습니다 - data_loader.add_estimated_demand()를 먼저 호출하세요")

    cols = ["node_id", "zone", "lat", "lon", "risk_score", "demand_kg", "is_depot"]
    nodes = pd.concat([pd.DataFrame(depot_rows)[cols], seg_rows[cols]], ignore_index=True)
    return nodes


def build_distance_matrix_km(nodes: pd.DataFrame) -> List[List[float]]:
    lats = nodes["lat"].values
    lons = nodes["lon"].values
    n = len(nodes)
    matrix = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            d = haversine_km(lats[i], lons[i], lats[j], lons[j])
            matrix[i][j] = d
            matrix[j][i] = d
    return matrix


def assign_vehicles_to_depots(num_vehicles: int, depot_zones: List[str]) -> List[int]:
    """차량 i가 어느 depot(노드 인덱스, 0-based, depot은 노드 리스트 맨 앞)에서 출발할지 배정.
    차량 수가 depot 수와 같으면 1:1, 다르면 라운드로빈."""
    return [i % len(depot_zones) for i in range(num_vehicles)]


def solve_vrp(nodes: pd.DataFrame, config: dict = None, time_limit_sec: int = 20) -> dict:
    """OR-Tools로 VRP를 풀고 결과를 dict로 반환.

    Returns:
        {
          "status": "solved" | "no_solution",
          "routes": [{"vehicle_id", "depot_zone", "node_sequence": [...], "segment_ids": [...],
                      "distance_km", "time_min", "cost_won"}],
          "dropped_segment_ids": [...],
          "total_distance_km", "total_cost_won", "num_covered", "num_total",
        }
    """
    if config is None:
        config = CONFIG

    depots = config["depot_location"]
    depot_zones = list(depots.keys())
    num_depots = len(depot_zones)
    num_vehicles = config["num_vehicles"]

    n = len(nodes)
    dist_matrix_km = build_distance_matrix_km(nodes)
    dist_matrix_int = [[int(round(d * DIST_SCALE)) for d in row] for row in dist_matrix_km]

    demand = nodes["demand_kg"].round().astype(int).tolist()
    risk_score = nodes["risk_score"].tolist()

    vehicle_depot_idx = assign_vehicles_to_depots(num_vehicles, depot_zones)  # depot은 노드 0..num_depots-1
    starts = vehicle_depot_idx
    ends = vehicle_depot_idx

    manager = pywrapcp.RoutingIndexManager(n, num_vehicles, starts, ends)
    routing = pywrapcp.RoutingModel(manager)

    # --- 거리(연료비) 콜백 = 목적함수의 arc cost ---
    fuel_cost_per_km = config["fuel_cost_per_km"] * config["objective_weight_distance"]

    def distance_cost_callback(from_index, to_index):
        from_node = manager.IndexToNode(from_index)
        to_node = manager.IndexToNode(to_index)
        km = dist_matrix_int[from_node][to_node] / DIST_SCALE
        return int(round(km * fuel_cost_per_km))

    transit_cost_idx = routing.RegisterTransitCallback(distance_cost_callback)
    routing.SetArcCostEvaluatorOfAllVehicles(transit_cost_idx)

    # --- 시간 콜백(이동시간 + 도착지 수거시간) = Time 차원 ---
    speed_kmh = config["avg_travel_speed_kmh"]
    service_min = config["collection_time_per_segment_min"]

    def time_callback(from_index, to_index):
        from_node = manager.IndexToNode(from_index)
        to_node = manager.IndexToNode(to_index)
        km = dist_matrix_int[from_node][to_node] / DIST_SCALE
        travel_min = km / speed_kmh * 60
        service = 0 if nodes.iloc[to_node]["is_depot"] else service_min
        return int(round(travel_min + service))

    time_cb_idx = routing.RegisterTransitCallback(time_callback)
    routing.AddDimension(
        time_cb_idx,
        0,
        config["max_route_duration_min"],
        True,  # start cumul to zero
        "Time",
    )

    # --- 용량(capacity) 차원 ---
    def demand_callback(from_index):
        node = manager.IndexToNode(from_index)
        return demand[node]

    demand_cb_idx = routing.RegisterUnaryTransitCallback(demand_callback)
    routing.AddDimensionWithVehicleCapacity(
        demand_cb_idx,
        0,
        [config["vehicle_capacity_kg"]] * num_vehicles,
        True,
        "Capacity",
    )

    # --- 인건비(차량 고정비) ---
    labor_cost = int(
        round(
            config["workers_per_vehicle"] * config["daily_wage_per_worker"] * config["objective_weight_labor"]
        )
    )
    for v in range(num_vehicles):
        routing.SetFixedCostOfVehicle(labor_cost, v)

    # --- 차량을 자기 zone(출발 depot의 zone)에만 묶기 ---
    # config.py 근거 주석 참고: 안 묶으면 OR-Tools가 인건비(고정비) 절감을 위해
    # 차량 수를 줄이려고 zone 경계를 넘나드는 비현실적인 해를 낸다(실측됨).
    # 참고: RoutingModel.SetAllowedVehiclesForIndex()가 이 ortools 버전(9.15)에서
    # 인자 타입을 어떻게 줘도 바인딩 오류(Span<int const> 변환 실패)를 내서,
    # 더 안정적인 VehicleVar(index).SetValues() 방식을 대신 사용함.
    if config["restrict_vehicle_to_home_zone"]:
        zones = nodes["zone"].tolist()
        for node in range(num_depots, n):
            allowed = [v for v in range(num_vehicles) if depot_zones[vehicle_depot_idx[v]] == zones[node]]
            if allowed:
                index = manager.NodeToIndex(node)
                # -1을 포함해야 AddDisjunction의 "보류(미방문)" 옵션이 계속 유효함
                routing.VehicleVar(index).SetValues(allowed + [-1])

    # --- 보류 허용(drop penalty) - depot 제외 세그먼트 노드만 ---
    if config["allow_drop_visits"]:
        for node in range(num_depots, n):
            index = manager.NodeToIndex(node)
            penalty = int(
                round(config["drop_penalty_base"] + risk_score[node] * config["drop_penalty_risk_scale"])
            )
            routing.AddDisjunction([index], penalty)

    search_params = pywrapcp.DefaultRoutingSearchParameters()
    search_params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    search_params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    search_params.time_limit.FromSeconds(time_limit_sec)

    solution = routing.SolveWithParameters(search_params)

    if solution is None:
        return {"status": "no_solution", "routes": [], "dropped_segment_ids": nodes.iloc[num_depots:]["node_id"].tolist(),
                "total_distance_km": 0.0, "total_cost_won": 0, "num_covered": 0, "num_total": n - num_depots}

    return _extract_solution(manager, routing, solution, nodes, num_depots, num_vehicles, vehicle_depot_idx,
                              depot_zones, dist_matrix_int, fuel_cost_per_km, labor_cost)


def _extract_solution(manager, routing, solution, nodes, num_depots, num_vehicles, vehicle_depot_idx,
                       depot_zones, dist_matrix_int, fuel_cost_per_km, labor_cost) -> dict:
    routes = []
    visited_segment_nodes = set()
    total_distance_km = 0.0
    total_cost_won = 0

    time_dim = routing.GetDimensionOrDie("Time")

    for v in range(num_vehicles):
        index = routing.Start(v)
        node_sequence = []
        route_distance_km = 0.0

        while not routing.IsEnd(index):
            node = manager.IndexToNode(index)
            node_sequence.append(node)
            if node >= num_depots:
                visited_segment_nodes.add(node)
            index = solution.Value(routing.NextVar(index))
            next_node = manager.IndexToNode(index)
            route_distance_km += dist_matrix_int[node][next_node] / DIST_SCALE
        end_node = manager.IndexToNode(index)
        node_sequence.append(end_node)

        segment_ids = [nodes.iloc[nd]["node_id"] for nd in node_sequence if nd >= num_depots]
        vehicle_used = len(segment_ids) > 0

        route_time_min = solution.Value(time_dim.CumulVar(routing.End(v)))
        route_cost = int(round(route_distance_km * fuel_cost_per_km)) + (labor_cost if vehicle_used else 0)

        routes.append(
            {
                "vehicle_id": v,
                "depot_zone": depot_zones[vehicle_depot_idx[v]],
                "node_sequence": node_sequence,
                "segment_ids": segment_ids,
                "num_segments": len(segment_ids),
                "distance_km": round(route_distance_km, 2),
                "time_min": route_time_min,
                "cost_won": route_cost,
                "vehicle_used": vehicle_used,
            }
        )
        if vehicle_used:
            total_distance_km += route_distance_km
            total_cost_won += route_cost

    all_segment_nodes = set(range(num_depots, len(nodes)))
    dropped_nodes = all_segment_nodes - visited_segment_nodes
    dropped_segment_ids = [nodes.iloc[nd]["node_id"] for nd in dropped_nodes]

    return {
        "status": "solved",
        "routes": routes,
        "dropped_segment_ids": dropped_segment_ids,
        "total_distance_km": round(total_distance_km, 2),
        "total_cost_won": total_cost_won,
        "num_covered": len(visited_segment_nodes),
        "num_total": len(all_segment_nodes),
    }
