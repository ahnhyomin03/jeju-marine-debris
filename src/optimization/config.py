"""
경로 최적화(VRP) 운영 파라미터.

⚠️ 이 파일의 값 대부분은 "잠정 추정치(provisional)"이다. 실측 데이터(차량 대수·
적재용량·인건비 단가·예산·집하장 좌표)는 제주도 관내 여러 읍면동에 접수한
정보공개청구 회신을 기다리는 중이며(`jeju_final_action_list.md` 참고), 대회
마감(2026-07-17) 전에 도착하지 않을 수 있다.

회신이 오면 **이 파일의 해당 필드만 실측치로 교체**하면 나머지 파이프라인
(route_optimizer.py, baseline.py, run_optimization.py)은 코드 수정 없이
그대로 재실행된다 - 어느 필드를 어느 청구 회신으로 교체해야 하는지는
프로젝트 루트의 README_optimization.md 표를 참고할 것.

값 옆에 근거를 남기는 규칙:
  - "실측": 정보공개포털에서 문서로 확인된 값
  - "가정치": 출처 없이 추정한 값 (정보공개청구 회신 도착 시 최우선 교체 대상)
"""

# ============================================================
# 1. 사용자 정의 잠정 파라미터 (요청서 원문 그대로 유지)
# ============================================================

PROVISIONAL_PARAMS = {
    # --- 차량 관련 ---
    # 근거(실측): 정보공개포털에서 "읍면동당 전용 수거차량 1대" 운영 패턴이
    #   다수 확인됨(구좌읍 90누2186, 안덕면 89두0144, 한경면 90서0937 등 -
    #   jeju_final_action_list.md 참고). 9개 읍면동 중 8곳에서 동일 패턴 확인.
    # 근거(가정치): 정확한 적재용량은 미확인 -> 국내 유사 지자체 1.5톤 트럭
    #   통상 스펙으로 가정.
    "num_vehicles": 4,            # 잠정: 4개 zone(김녕리·사계리·차귀도·위미)에 각 1대. 청구 4 회신 도착 시 교체
    "vehicle_capacity_kg": 1500,  # 가정치: 1.5톤 트럭 적재량 가정. 청구 4 회신 도착 시 교체
    "depot_location": None,       # 아래 PROVISIONAL_DEPOTS로 대체 - TODO: 실제 집하장 좌표로 교체 필요
                                   #   (조천읍에서 "집하장" 존재가 문서로 확인됨, 정확한 좌표는 회신 대기)

    # --- 인건비 관련 ---
    # 근거(가정치): 2026년 제주 지역 공공근로/일용직 통상 임금 참고 추정.
    # 근거(실측 대기): 남원읍에서 "상시수거 근로계약" 문서 존재 확인(87두4314) -
    #   실제 단가는 정보공개청구 회신 대기 중.
    "daily_wage_per_worker": 90000,  # 가정치(원/일). 청구 5(인력/인건비) 회신 도착 시 교체
    "workers_per_vehicle": 2,        # 가정치: 차량 1대당 작업인원 2명

    # --- 시간 제약 ---
    "work_start_hour": 9,             # 가정치
    "work_end_hour": 18,               # 가정치
    "max_route_duration_min": 480,    # 가정치: 하루 최대 작업시간(분) = 8시간

    # --- 비용 함수 가중치 ---
    "fuel_cost_per_km": 200,                  # 가정치(원/km)
    "collection_time_per_segment_min": 15,    # 가정치: 세그먼트(500m) 1곳당 평균 수거 소요시간
}

# ============================================================
# 2. Depot(집하장) 잠정 좌표
# ============================================================
# 실제 집하장 좌표는 아직 없음(정보공개청구 회신 대기). 대신 이미 MEIS
# 지도+Google Places로 정밀 확보해둔 "국가 해안쓰레기 모니터링 지점" 좌표를
# 임시 depot으로 사용한다 (docs/historical_join_results.md 3-1절 참고).
# 실제로는 모니터링 지점과 집하장이 다른 곳일 가능성이 높으므로, 이건 어디까지나
# "zone 중심 근방의 실존 좌표"라는 의미에서 세그먼트 중심점보다 나은 근사일 뿐이다.
#
# TODO: 정보공개청구 회신(조천읍 집하장 등)이 도착하면 이 dict를 실제
# 집하장 좌표로 교체할 것. 값 형식은 {zone명: (lat, lon)}으로 유지하면
# data_loader.py/route_optimizer.py 수정 없이 그대로 반영됨.
PROVISIONAL_DEPOTS = {
    "제주 김녕리": (33.5588, 126.7543),
    "제주 사계리": (33.2231, 126.2975),
    "제주 차귀도": (33.3092, 126.1654),  # 자구내포구(차귀도 맞은편 마을) 기준
    "제주 위미": (33.2747, 126.6598),
}
PROVISIONAL_PARAMS["depot_location"] = PROVISIONAL_DEPOTS

# ============================================================
# 3. 추가로 필요한 기술 파라미터 (사용자 요청서에는 없었지만 VRP 모델을
#    돌리려면 필요한 값들 - 전부 가정치, 별도 섹션으로 명확히 분리)
# ============================================================

ADDITIONAL_PARAMS = {
    # 이동 평균 속도 - 시간 제약(max_route_duration_min) 계산에 필요.
    # 가정치: 해안 도로/농어촌도로 평균 주행 속도로 가정.
    "avg_travel_speed_kmh": 30,

    # 세그먼트별 예상 수거량(kg) 근사 함수 파라미터 - 실측 세그먼트별 수거량이
    # 없어 risk_score(0~1)에 비례하는 선형 근사로 대체.
    # 가정치: 실측 kg 데이터(zone 단위 평균 4.4~85.2kg/이벤트)는 세그먼트가
    # 아니라 zone 대표지점 1곳의 수거량이라 세그먼트 단위로 나눠 쓰면
    # 비현실적으로 작아짐(zone_risk_summary.csv 참고) - 대신 500m 세그먼트
    # 하나에 쌓이는 쓰레기량을 "낮은 우선순위 15kg ~ 높은 우선순위 60kg"
    # 범위로 가정하고 risk_score로 선형 보간한다.
    "segment_base_demand_kg": 15,      # risk_score=0일 때 가정 수거량
    "segment_risk_demand_scale_kg": 45,  # risk_score=1일 때 추가되는 가정 수거량 (base+scale=60kg)

    # 목적함수 가중치 - 거리비용/인건비 항목을 조절 가능하게 분리.
    "objective_weight_distance": 1.0,
    "objective_weight_labor": 1.0,

    # 용량/시간 제약상 이번 라운드에 다 못 도는 세그먼트를 강제로 실패시키지
    # 않고 "다음 라운드로 보류"하도록 허용(OR-Tools의 disjunction/drop penalty
    # 사용). risk_score가 높을수록 보류 페널티를 크게 줘서 우선순위 높은
    # 곳부터 채택되게 한다.
    "allow_drop_visits": True,
    "drop_penalty_base": 100_000,       # risk_score=0인 세그먼트를 못 갈 때 페널티
    "drop_penalty_risk_scale": 900_000,  # risk_score=1일 때 추가 페널티 (base+scale=1,000,000)

    # 우선순위 필터링 기본값 - risk_score 상위 몇 %가 아니라 "상위 몇 개 zone"으로 정의.
    # 이유: risk_score가 세그먼트가 아니라 zone 단위로 동일값이라(고유값 4개뿐)
    #   percentile(%) 필터는 이 데이터 해상도와 안 맞는다 - zone 경계에서만
    #   끊길 수 있어 "상위 X%를 요청했는데 실제로는 zone 하나가 통째로 더
    #   들어가 다른 비율이 선택되는" 상황이 생긴다. 그래서 필터 자체를
    #   zone 해상도에 맞는 "위험도 상위 N개 zone(전체 4개 중)"으로 정의함
    #   (data_loader.filter_priority_zones 참고).
    # 잠정: 4개 zone(김녕리·사계리·차귀도·위미) 중 위험도 상위 2개(현재 데이터
    #   기준 차귀도·김녕리)를 이번 라운드 대상으로 삼음 - 전체 세그먼트의 약 66%.
    "priority_zone_count": 2,

    # 차량을 자기 zone(출발 depot의 zone)에만 묶을지 여부.
    # 근거(실측): "읍면동당 전용 수거차량 1대" 운영 패턴(jeju_final_action_list.md) -
    #   각 읍면동 트럭은 자기 구역만 도는 게 현실적. False로 두면 OR-Tools가
    #   인건비(고정비) 절감을 위해 차량 수를 줄이려고 zone 경계를 넘어
    #   재배치하는 비현실적인 해를 낼 수 있음(실제로 테스트 중 관측됨).
    "restrict_vehicle_to_home_zone": True,
}

# 두 dict를 하나로 합쳐서 다른 모듈에서는 CONFIG 하나만 보면 되게 함
CONFIG = {**PROVISIONAL_PARAMS, **ADDITIONAL_PARAMS}


def describe_provisional_fields() -> None:
    """어떤 필드가 잠정치인지 콘솔에 요약 출력 (리포트용)."""
    print("=" * 60)
    print("⚠️  아래 파라미터는 전부 잠정 추정치입니다 (정보공개청구 회신 대기 중)")
    print("=" * 60)
    for key, value in CONFIG.items():
        print(f"  {key}: {value}")
    print("\n정보공개청구 회신 도착 시 교체 방법: README_optimization.md 참고")


if __name__ == "__main__":
    describe_provisional_fields()
