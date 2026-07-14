"""
경로 최적화(VRP) 운영 파라미터.

⚠️ **4개 zone(김녕리·사계리·차귀도·위미) 중 실측 검증된 곳은 한경면(=차귀도 zone)
1곳뿐이다.** 한경면은 2025년 정보공개청구 회신(청구5 인력/인건비, 청구6 예산집행)이
도착해 인건비 단가·연간 예산을 실측치로 반영했다(`HANGYEONG_ACTUAL_2025` 참고).
나머지 3개 zone(김녕리·사계리·위미)은 아직 상세 회신이 없어 "정보목록 건수" proxy로
인력 규모를 추정한 값이며, 이 사실은 모든 출력물(리포트/CSV/지도)에 명시해야 한다
(`ZONE_DATA_CONFIDENCE` 참고).

이 파일의 나머지 값들(차량 대수·적재용량·집하장 좌표 등)은 여전히 "잠정
추정치(provisional)"이다. 회신이 오면 **이 파일의 해당 필드만 실측치로 교체**하면
나머지 파이프라인(route_optimizer.py, baseline.py, run_optimization.py,
generate_recommendation.py)은 코드 수정 없이 그대로 재실행된다 - 어느 필드를 어느
청구 회신으로 교체해야 하는지는 프로젝트 루트의 README_optimization.md 표를 참고할 것.

값 옆에 근거를 남기는 규칙:
  - "실측": 정보공개포털에서 문서로 확인된 값
  - "추정": 실측값이 없어 proxy(정보목록 건수 등)로 근사한 값 (실측 회신 도착 시 최우선 교체 대상)
  - "가정치": 출처 없이 추정한 값 (정보공개청구 회신 도착 시 최우선 교체 대상)
"""

import calendar

# ============================================================
# 0. 실측 데이터 — 한경면(=제주 차귀도 zone), 2025년 정보공개청구 회신 도착분
# ============================================================

HANGYEONG_ACTUAL_2025 = {
    "vehicle": {
        "type": "포터Ⅱ",
        "plate": "90서0937",
        "note": "해양쓰레기 운송용이 아니라 기간제근로자 현장출동용 관용차. "
                 "실제 쓰레기 운반은 그때그때 크레인·덤프트럭·선박을 별도 임차함.",
    },
    "personnel": {
        "바다환경지킴이": {"인원": 19, "근무": "1일 7시간, 주5일(토일휴무), 3~10월"},
        "일시사역": {"인원": 19, "근무": "1일 8시간, 주5일(토일휴무), 1~2월+11~12월"},
    },
    "차귀도_배편비용": 20000,  # 원 - 단위 미확인(1인당 1회인지 대절당 1회인지 회신 문서에
                              # 명시 없음). 확인 전까지 아래 비용 계산에는 반영하지 않음
                              # (과대/과소 계상 방지) - 원문 재확인 후 route_optimizer의
                              # 차귀도 전용 배편비 항목으로 추가할 것.
    "budget_2025": {
        "인건비": 400_813_000,       # 기간제근로자등보수 101-04
        "장비임차비": 1_870_000,      # 사무관리비 201-01 (크레인, 덤프트럭)
        "처리비": 160_724_000,        # 시설비 401-01
    },
    "budget_2024": {
        "인건비": 343_110_000,
        "장비임차비": 1_200_000,      # 운송용 선박
        "처리비": 175_247_000,
    },
}


def _weekdays_in_month(year: int, month: int) -> int:
    """월~금 평일 수. 공휴일은 미반영(회신 문서에 공휴일 예외 명시가 없어 주5일제
    원칙 그대로 적용 - 실제보다 근무일수를 약간 과대추정할 수 있음)."""
    cal = calendar.monthcalendar(year, month)
    return sum(1 for week in cal for i, day in enumerate(week) if day != 0 and i < 5)


def compute_hangyeong_person_days(year: int = 2025) -> dict:
    """HANGYEONG_ACTUAL_2025 인력 스펙 -> 연간 총 투입 인일(person-days).

    바다환경지킴이: 19명 x 3~10월(8개월) 각 월의 평일수 합
    일시사역:       19명 x (1~2월+11~12월, 4개월) 각 월의 평일수 합
    """
    baehwan_months = range(3, 11)
    ilsi_months = [1, 2, 11, 12]

    baehwan_days = sum(_weekdays_in_month(year, m) for m in baehwan_months)
    ilsi_days = sum(_weekdays_in_month(year, m) for m in ilsi_months)

    baehwan_n = HANGYEONG_ACTUAL_2025["personnel"]["바다환경지킴이"]["인원"]
    ilsi_n = HANGYEONG_ACTUAL_2025["personnel"]["일시사역"]["인원"]

    return {
        "baehwan_workdays_per_year": baehwan_days,
        "ilsi_workdays_per_year": ilsi_days,
        "baehwan_person_days": baehwan_n * baehwan_days,
        "ilsi_person_days": ilsi_n * ilsi_days,
        "total_person_days": baehwan_n * baehwan_days + ilsi_n * ilsi_days,
    }


def compute_daily_wage_from_actual(year: int = 2025) -> float:
    """1인 1일 인건비 단가(원) = 실측 인건비 총액 / 연간 총 투입 인일.

    ⚠️ 바다환경지킴이(1일 7시간)와 일시사역(1일 8시간)을 하나의 평균 단가로
    뭉갠 값이다 - 회신 문서가 인건비를 항목(101-04) 총액으로만 제공하고
    인력군별로 분리돼 있지 않기 때문. 인력군별 단가가 확인되면 이 함수를
    두 값으로 분리해야 함(TODO, 청구5 후속 회신 대기).
    """
    person_days = compute_hangyeong_person_days(year)["total_person_days"]
    labor_won = HANGYEONG_ACTUAL_2025["budget_2025"]["인건비"]
    return labor_won / person_days


HANGYEONG_PERSON_DAYS_2025 = compute_hangyeong_person_days(2025)  # {'total_person_days': 4959, ...}
HANGYEONG_DAILY_WAGE_WON = compute_daily_wage_from_actual(2025)  # ≈ 80,825원/인일

# 인건비 + 장비임차비 + 처리비 = 한경면(차귀도 zone) 2025년 실측 연간 총비용(≈5.63억원).
# baseline.py의 "실측 baseline" 비교 기준으로 사용.
HANGYEONG_ANNUAL_TOTAL_WON = sum(HANGYEONG_ACTUAL_2025["budget_2025"].values())

# ============================================================
# 0-1. zone <-> 읍면동 매핑, zone별 인력규모 추정 (실측 1개 zone + proxy 추정 3개 zone)
# ============================================================
# ⚠️ 한경면(=제주 차귀도)만 실측. 나머지 3개 zone(김녕리·사계리·위미)은 상세 정보공개청구
# 회신이 아직 없어 "정보목록 건수"(jeju_haeyang_ssuregi_infolist_raw.csv)를 활동량 proxy로
# 삼아 한경면 인력규모(38명) 대비 비율로 근사한 추정치다 - 실측이 아니며, 검증되지 않은 가정
# ("정보목록 건수가 많을수록 실제 수거 활동/인력 투입도 비례할 것")에 의존한다.
ZONE_TO_MYEON = {
    "제주 김녕리": "제주시 구좌읍",
    "제주 사계리": "서귀포시 안덕면",
    "제주 차귀도": "제주시 한경면",
    "제주 위미": "서귀포시 남원읍",
}

# jeju_haeyang_ssuregi_infolist_raw.csv 기준 읍면동별 정보목록 건수(조사 시점 스냅샷).
# 값이 갱신되면 이 dict만 바꾸면 됨 - 아래 계산 로직은 그대로 재사용됨.
ZONE_INFO_LIST_COUNT = {
    "제주 김녕리": 38,   # 구좌읍
    "제주 사계리": 8,    # 안덕면
    "제주 차귀도": 50,   # 한경면 (실측 zone 자신 - 아래서는 proxy 대신 실측치를 직접 씀)
    "제주 위미": 41,     # 남원읍
}

ZONE_DATA_CONFIDENCE = {
    "제주 김녕리": "추정(정보목록 건수 proxy)",
    "제주 사계리": "추정(정보목록 건수 proxy)",
    "제주 차귀도": "실측(한경면 정보공개청구 회신)",
    "제주 위미": "추정(정보목록 건수 proxy)",
}

HANGYEONG_TOTAL_PERSONNEL = (
    HANGYEONG_ACTUAL_2025["personnel"]["바다환경지킴이"]["인원"]
    + HANGYEONG_ACTUAL_2025["personnel"]["일시사역"]["인원"]
)  # 38명


def estimate_zone_personnel() -> dict:
    """zone별 투입 인원 추정치(명). 차귀도는 실측(38명), 나머지는
    '정보목록 건수 / 한경면 건수 * 한경면 인원(38명)'으로 근사한 proxy 추정치.

    실측 회신이 오면 이 함수 대신 그 zone의 실측 인원을 바로 ZONE_PERSONNEL_ESTIMATE에
    꽂으면 되고, 나머지 계산(baseline.py의 시나리오 비교 등)은 수정 없이 그대로 동작한다.
    """
    hangyeong_count = ZONE_INFO_LIST_COUNT["제주 차귀도"]
    result = {}
    for zone, count in ZONE_INFO_LIST_COUNT.items():
        if zone == "제주 차귀도":
            result[zone] = HANGYEONG_TOTAL_PERSONNEL  # 실측
        else:
            result[zone] = round(count / hangyeong_count * HANGYEONG_TOTAL_PERSONNEL)
    return result


ZONE_PERSONNEL_ESTIMATE = estimate_zone_personnel()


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
    # 근거(실측): 한경면 2025년 인건비 회신(청구5) 도착 -> HANGYEONG_ACTUAL_2025 기준
    #   1인 1일 단가 = 400,813,000원 / 4,959인일 ≈ 80,825원
    #   (compute_daily_wage_from_actual() 참고). 구 가정치(90,000원)는 폐기.
    # 근거(가정): 다른 3개 zone에도 "임금 단가는 지역별로 크게 다르지 않을 것"이라는
    #   가정 하에 이 실측 단가를 그대로 적용한다 - 검증되지 않은 가정이며, zone별로
    #   실제로 다르다면 최우선 교체 대상. 인력 "규모"만 zone별로 다르게
    #   추정함(ZONE_PERSONNEL_ESTIMATE 참고, 한경면 외 3개 zone은 proxy 추정치).
    "daily_wage_per_worker": HANGYEONG_DAILY_WAGE_WON,  # 실측 기반값(원/일, 한경면 2025)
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
    print("⚠️  아래 파라미터 중 daily_wage_per_worker는 실측(한경면), 나머지는 잠정 추정치입니다")
    print("=" * 60)
    for key, value in CONFIG.items():
        print(f"  {key}: {value}")
    print("\n정보공개청구 회신 도착 시 교체 방법: README_optimization.md 참고")


def describe_data_confidence() -> None:
    """zone별 데이터 신뢰도(실측/추정) 요약 출력 - 리포트/발표용.

    ⚠️ 현재 1/4 zone(한경면=차귀도)만 실측 검증됨. 나머지 3개 zone은 정보목록
    건수 proxy로 추정한 값이다.
    """
    print("=" * 60)
    print("⚠️  현재 1/4 zone(한경면=차귀도)만 실측 검증됨 - 나머지 3개 zone은 추정치")
    print("=" * 60)
    print(f"  1인 1일 인건비 단가: {HANGYEONG_DAILY_WAGE_WON:,.0f}원 (실측, 한경면 2025 기준, 전 zone 공통 적용 - 가정)")
    print(f"  한경면(차귀도) 2025년 실측 연간 총비용: {HANGYEONG_ANNUAL_TOTAL_WON:,}원")
    print(f"    (인건비 {HANGYEONG_ACTUAL_2025['budget_2025']['인건비']:,} + "
          f"장비임차비 {HANGYEONG_ACTUAL_2025['budget_2025']['장비임차비']:,} + "
          f"처리비 {HANGYEONG_ACTUAL_2025['budget_2025']['처리비']:,})")
    print("\n  zone별 투입 인력 규모 및 데이터 신뢰도:")
    for zone, myeon in ZONE_TO_MYEON.items():
        personnel = ZONE_PERSONNEL_ESTIMATE[zone]
        confidence = ZONE_DATA_CONFIDENCE[zone]
        count = ZONE_INFO_LIST_COUNT[zone]
        print(f"    {zone} ({myeon}): {personnel}명 [{confidence}, 정보목록 {count}건]")


if __name__ == "__main__":
    describe_provisional_fields()
    print()
    describe_data_confidence()
