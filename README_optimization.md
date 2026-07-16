# 경로 최적화(VRP) 모듈 안내

제주 해안쓰레기 수거 경로를 OR-Tools로 최적화하는 프로토타입. 2026 제주
공공데이터·AI 창업경진대회(마감 7/17) 출품용.

**핵심 전제: 실측 운영 데이터(차량 대수·적재용량·인건비·예산·집하장 좌표)가
대부분 없다.** 4개 zone 중 한경면(차귀도)만 정보공개청구 회신으로 완전 실측
반영됐고, 김녕리(구좌읍)는 제주시가 직접 제공한 CSV로 인력 규모·톤수까지
실측(비용단가만 한경면과 공유 가정)됐다. 사계리(안덕면)·위미(남원읍)는 서귀포시가
직접 제공한 CSV로 **톤수만** 실측 반영됐다 - 인력 규모·비용단가는 여전히
추정/가정이다(더 좁은 범위의 별도 하이브리드). 집하장 좌표는 한경면·구좌읍 2곳만
제주시 제공 주소를 Google Places로 지오코딩해 반영했다 - 나머지 항목(차량 대수·
적재용량 등)과 사계리·위미의 인력·비용단가·집하장은 여전히 잠정치다. 제주도 관내 읍면동에 접수한
정보공개청구 회신을 계속 기다리는 중이며(`jeju_final_action_list.md`,
`jeju_haeyang_ssuregi_infolist_raw.csv` 참고), 대회 마감 전에 도착하지 않을 수
있다. 그래서 이 모듈은 **"구조는 완성되어 있고, 숫자만 나중에 꽂으면 되는
상태"**를 목표로 만들어졌다 - 모든 잠정치는 `src/optimization/config.py` 한
파일에 몰아뒀고, 나머지 코드는 그 값이 바뀌어도 수정 없이 재실행된다.

## 실행 방법 (반드시 읽을 것 — venv 필수)

`ortools`를 pip로 설치하면 anaconda 배포판 pandas/numpy와 **바이너리
충돌로 파이썬 프로세스가 그냥 죽는다(세그폴트)** - 실제로 이 프로젝트
개발 중 겪은 문제다. 절대로 전역 anaconda 환경에 `pip install ortools`를
하지 말 것. 대신 프로젝트 전용 가상환경을 쓴다:

```bash
cd jeju-marine-debris
python3 -m venv .venv          # 이미 만들어져 있으면 생략
source .venv/bin/activate
pip install -r requirements-optimization.txt

python -m src.optimization.run_optimization
```

`.venv/`는 `.gitignore`에 이미 등록돼 있어 커밋되지 않는다. 메인 파이프라인
(`requirements.txt`, anaconda 환경)과는 완전히 분리된 별도 환경이니
기존 스크립트(`src/models/`, `src/analysis/` 등)는 지금처럼 anaconda
환경에서 그대로 실행하면 된다.

## 파일 구조

```
src/optimization/
  config.py                  # 잠정 파라미터 + 한경면 실측 데이터(HANGYEONG_ACTUAL_2025) + zone별 인력규모 추정
  data_loader.py              # 세그먼트 로드/더미생성, 우선순위 필터링, 예상 수거량 추정
  route_optimizer.py          # OR-Tools multi-depot CVRPTW 모델 본체
  baseline.py                  # 라우팅 baseline 비교 + 인력운영 baseline(zone당 고정 운영 vs 우선순위 재배치) 비교
  visualize.py                  # folium 지도 시각화 (zone별 색상 구분, 데이터 신뢰도 note 지원)
  run_optimization.py           # 기존 실행 스크립트 (다중 라운드 포함 end-to-end, 라우팅 절감만 비교)
  generate_recommendation.py    # 최종 추천 모델 - 추천 스케줄 + 인력운영 절감 시나리오까지 포함 (신규)
requirements-optimization.txt  # 이 모듈 전용 의존성 (venv에만 설치)
```

출력:
- `data/processed/optimization/optimized_routes.csv` - `run_optimization.py` 산출물, 라운드/차량별 방문 순서
- `docs/images/optimized_routes.html` - `run_optimization.py` 산출물, folium 지도 (라운드 1)
- `data/processed/optimization/recommended_schedule.csv` - `generate_recommendation.py` 산출물, 추천 수거 스케줄(zone·날짜·인원·비용·신뢰도)
- `docs/images/recommended_schedule_map.html` - `generate_recommendation.py` 산출물, 데이터 신뢰도 note가 포함된 지도
- `docs/recommendation_summary.md` - `generate_recommendation.py` 산출물, 실측/추정 구분표 + 절감 시나리오 + 교체 가이드

## 잠정치 → 실측 교체 매핑표

정보공개청구 회신이 도착하면 아래 표를 보고 `src/optimization/config.py`의
해당 필드만 바꾸고 `python -m src.optimization.run_optimization`(또는
`generate_recommendation.py`)을 재실행하면 된다. 코드 수정 불필요.

| config.py 필드 | 현재 값 | 교체할 정보공개청구 | 비고 |
|---|---|---|---|
| `num_vehicles` | 4 (zone당 1대 가정) | **청구4(차량/장비/선박현황)** | 읍면동별 실제 보유 대수 확인되면 zone별로 다르게 배정 가능하도록 `assign_vehicles_to_depots()` 조정 필요 |
| `vehicle_capacity_kg` | 1500 (1.5톤 가정) | **청구4(차량/장비/선박현황)** | 차량 톤수/모델 확인되면 교체 |
| `PROVISIONAL_DEPOTS` (= `depot_location`) | 차귀도·김녕리 ✅ **반영됨**: 한경면·구좌읍 실좌표(Google Places 지오코딩). 사계리·위미는 여전히 국가 모니터링 지점 좌표(대체값) | **신규(집하장 인프라 투자)**, 조천읍 집하장 보수공사 계약 문서 등 | 안덕면·남원읍 집하장 주소/좌표로 교체. `{zone명: (lat, lon)}` 형식만 유지하면 나머지 코드 수정 불필요 |
| `daily_wage_per_worker` | ✅ **반영됨**: 80,825원(실측, 한경면 2025 기준, `HANGYEONG_DAILY_WAGE_WON`) | ~~청구5(인력/인건비)~~ 완료 | 한경면 회신 도착 -> `config.compute_daily_wage_from_actual()`으로 역산. 단, 전 zone 공통 단가로 가정 적용 중 - zone별 단가가 확인되면 dict로 분리 필요 |
| `ZONE_PERSONNEL_ESTIMATE`(zone별 인력 규모) | 차귀도 ✅ 완전 실측(38명), 김녕리 ✅ 인력만 실측(30명, 제주시 제공 CSV) - 비용단가는 한경면과 공유 가정(하이브리드), 사계리·위미는 톤수만 실측(서귀포시 제공 CSV, `SAGYE_ACTUAL_TONNAGE`/`WIMI_ACTUAL_TONNAGE`) - 인력 규모는 여전히 정보목록 건수 proxy 추정 | **청구5(인력/인건비)** - 안덕면·남원읍(김녕리는 완료) | 남원읍은 근로계약 문서(87두4314) 존재 확인됨 - 최우선 후보. 김녕리 비용단가 분리는 구좌읍 청구5(인건비) 필요(예산이 제주시 전체 통합이라 현재 분리 불가). `docs/recommendation_summary.md` 1절 표 참고 |
| 집하장 좌표(9개 읍면동, 한경면·구좌읍 포함) | ✅ **반영됨**: 제주시 제공 `해양쓰레기_집하장_위치.csv`(주소) + `jejusi_depot_coords.csv`(Google Places 지오코딩 좌표) - `PROVISIONAL_DEPOTS`에 한경면·구좌읍 실좌표 반영 완료. ⚠️ 지번주소 기반 지오코딩이라 ±수십m 오차 가능(특히 "산48" 등 임야 지번) | `config.JEJUSI_DEPOT_ADDRESSES`(주소)/`JEJUSI_DEPOT_COORDS`(좌표) | ~~수동 지오코딩~~ 완료(한경면·구좌읍). 나머지 7개 읍면동 좌표는 확보돼 있으나 우리 4개 zone과 안 겹쳐 미사용 - zone이 늘어나면 그대로 재사용 가능 |
| `workers_per_vehicle` | 2명 (가정치) | **청구5(근로내용확인서★★★법정기재사항=근무일/시간/임금)** | 애월읍 근로내용확인서가 가장 확실한 출처(근무일자·시간·임금 법정 기재) |
| baseline 비교의 `real_budget_won` 인자 (`baseline.compare_to_baseline`) | 차귀도 zone은 ✅ **반영 가능**: `config.HANGYEONG_ANNUAL_TOTAL_WON`(563,407,000원)을 넘기면 됨. 다른 zone은 아직 없음 | **청구6(예산집행)** - 나머지 3개 zone | `compare_to_baseline(result, nodes, real_budget_won=HANGYEONG_ANNUAL_TOTAL_WON)`으로 호출. 인력운영 시나리오는 `baseline.compare_priority_reallocation()`이 이미 이 값을 자동으로 씀 |
| 차귀도 관련 전반(집하장, 차량 운영방식) | ✅ 부분 반영: 인건비·연간예산 실측, 선박임차 등 운영방식은 여전히 가정 | **청구2(차귀도 지점 직결★)** 후속 | 차귀도는 선박 임차로 본도 이송하는 무인도 특수 사례(`jeju_final_action_list.md` 2번 참고) - 배편비용(20,000원/건, 단위 미확인)은 아직 비용 계산에 미반영. 육지 트럭 기반 모델과 다른 전용 로직 검토는 여전히 필요 |
| 위미 관련 전반 | 톤수는 ✅ 실측(서귀포시 제공 CSV, `WIMI_ACTUAL_TONNAGE`), 인력규모는 여전히 proxy 추정 | **청구1(위미 지점 직결★)** | |
| `fuel_cost_per_km`, `collection_time_per_segment_min`, `avg_travel_speed_kmh`, `segment_base_demand_kg`, `segment_risk_demand_scale_kg`, `drop_penalty_*` | 전부 가정치(출처 없음) | 해당하는 정보공개청구 없음 | 실측 세그먼트별 수거량 데이터가 생기기 전까지는 가정치 유지. 근거는 각 필드 옆 주석 참고 |
| `generate_recommendation.REDUCED_VISITS_PER_YEAR`(연 12회 가정) | 근거 없는 가정치 | 해당하는 정보공개청구 없음 | 우선순위 하위 zone의 실제 적정 점검 주기 관련 문서가 나오면 교체 |

**2026-07-16 기준 진행 상황**: 한경면(차귀도) 청구5·6 회신 도착으로 인건비 단가·차귀도 연간예산 행이
완전 실측으로 반영됨. 이어서 제주시가 직접 제공한 CSV(정보공개청구 아님, `data/raw/jejusi/`)로
김녕리(구좌읍) 인력 규모(30명)·톤수가 실측 반영됨 - 단, 예산 자료가 제주시 전체 통합이라 비용단가는
여전히 한경면과 공유하는 가정이다(하이브리드). 이어서 서귀포시가 직접 제공한 CSV(`data/raw/seogwipo/`)로
사계리(안덕면)·위미(남원읍)의 **톤수만** 실측 반영됨 - 인력 규모·비용단가는 여전히 추정/가정이다
(김녕리보다 더 좁은 범위의 별도 하이브리드, `config.ZONE_LABOR_COST_TIER`에서 명시적으로 구분됨).
현재 상태: **톤수는 4/4 zone 전부 실측. 인력·비용까지 실측/하이브리드인 zone은 완전 실측 1/4(차귀도) +
하이브리드 1/4(김녕리) 뿐이고, 나머지 2/4(사계리·위미)는 톤수만 실측인 하이브리드**. 상세 계산 근거·
zone별 신뢰도 구분·절감 시나리오는 `docs/recommendation_summary.md`를 참고할 것 - 이 한계를 명시하는 문서다.

## 결과 해석 시 주의할 점 (전부 실행 중 실제로 확인된 특성)

1. **risk_score는 세그먼트가 아니라 zone 단위로 동일한 값이다.**
   (`docs/chagwido_wave_gap_investigation.md`, `zone_controlled_spatial_check.csv`로
   세그먼트 단위 차등에 근거가 없음이 이미 확인됨.) 그래서 이 모듈은
   **"세그먼트 상위 N%" percentile 필터를 쓰지 않는다** - risk_score
   고유값이 zone당 1개(전체 4개)뿐이라 percentile 경계가 zone 안에서
   딱 걸치면 zone 하나가 통째로 더 들어가거나 빠지는 식이라, 애초에
   percentile이라는 개념 자체가 이 데이터 해상도와 안 맞는다. 대신
   `filter_priority_zones()`가 **"risk_score 기준 상위 N개 zone(기본값
   `priority_zone_count=2`)을 통째로 선택"**하는 zone 단위 필터를 쓴다 -
   이름과 로직이 실제 데이터 해상도를 그대로 반영하도록 설계했다.


2. **차량은 자기 zone(출발 depot)에만 묶여 있다** (`restrict_vehicle_to_home_zone=True`).
   이 제약이 없으면 OR-Tools가 인건비(차량당 고정비) 절감을 위해 zone
   경계를 넘어 차량을 재배치하는 비현실적인 해를 낸다 - 실제로 개발 중
   이 현상을 겪고 나서 추가한 제약이다.
3. **하루(1라운드) 안에 우선순위 대상을 다 못 돈다.** 세그먼트 500m당
   수거시간 15분(가정치) × 하루 8시간(가정치) 제약상, zone 1대의 트럭이
   하루에 처리 가능한 세그먼트는 30개 안팎이다. 나머지는
   `AddDisjunction`으로 "보류(다음 라운드)" 처리되고, `run_optimization.py`가
   `MAX_ROUNDS`까지 자동으로 반복하며 남은 세그먼트를 추정한다. 잠정치
   기준으로는 zone당 필요 일수가 두 자릿수로 나올 수 있는데, 이건 버그가
   아니라 "차량이 zone당 1대뿐"이라는 가정 자체가 만드는 현실적인 병목이다
   (실측 데이터로 대수가 늘어나면 당연히 줄어든다).
4. **baseline 비교 시 커버리지가 다를 수 있다.** baseline(비최적화)은
   용량·시간 제약 없이 "전부 다 돈다"고 가정하고 계산하지만, 최적화 쪽은
   하루 제약 안에서 우선순위 높은 곳부터 채택한다. 그래서 절감률 숫자만
   보지 말고 `compare_to_baseline()`이 같이 출력하는 커버 세그먼트 수
   차이를 반드시 같이 봐야 한다.
5. **"라우팅 절감"과 "인력운영 절감"은 서로 다른 숫자다.** `run_optimization.py`가
   보여주는 절감률(42.6%)은 같은 세그먼트를 순서대로 다 도는 것 대비 OR-Tools가
   더 짧은 경로로 도는 데서 오는 절감(거리/연료비)이다. `generate_recommendation.py`가
   추가로 보여주는 인력운영 절감률(35.3%)은 완전히 다른 비교로, "4개 zone 전부
   한경면처럼 연중 고정 인력을 배치"하는 것 대비 "위험도 상위 zone에만 그 수준을
   유지하고 나머지는 월 1회 점검으로 축소"하는 데서 오는 절감(인건비/장비비)이다.
   두 절감률을 더하거나 같은 것으로 착각하지 말 것 - `docs/recommendation_summary.md`
   4절에 두 시나리오가 분리되어 있다.
