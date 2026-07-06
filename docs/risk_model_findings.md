# 세그먼트 위험도 모델링 결과와 한계

작성일: 2026-07-06

세그먼트 단위(1,304개, `data/processed/gis/segment_ai_features.csv`) 해양쓰레기
위험도 분류 모델을 만드는 과정에서 발견한 것들을 정리. 결론부터 말하면
**지금 데이터로는 "세그먼트 단위" 위험도 지도는 근거가 없고, "zone(4개)
단위" 위험도만 정직한 수준**이다.

## 1. 데이터 구조

`data/processed/gis/segment_ai_features.csv`는 해안선 세그먼트 1,304개를
기존 국가 해안쓰레기 모니터링 4개 zone(김녕리·사계리·차귀도·위미)에
최근접 좌표 매칭한 뒤, 각 zone의 실측 이벤트(날짜별 kg/ea/l)를 그 zone에
매칭된 모든 세그먼트에 그대로 복제해서 만든 long-format 테이블(59,269행)이다.
즉 같은 (zone, date) 이벤트를 공유하는 세그먼트들은 **타깃값이 원래부터
완전히 동일**하다.

## 2. train_risk_model.py: 숨은 데이터 누수 발견

`kg_risk_grade`(Low/Medium/High) 분류에서 `segment_id`를 그룹 키로 한
`GroupShuffleSplit`(group_segment)을 썼는데, random split과 마찬가지로
macro F1이 **1.000**이 나와 조사함.

**원인**: 한 zone 안에서도 수백 개 세그먼트가 `nearest_weather_station`/
`nearest_wave_station` 조합을 공유해서, 같은 날짜엔 사실상 2~4개의
서로 다른 feature 조합만 존재하고 나머지는 전부 그 복제본이다(타깃도
zone+date 단위로 동일하게 복제됨). `segment_id`만 그룹 키로 쓰면 "같은
실측 이벤트"의 다른 복제 세그먼트가 train/test에 걸쳐 나뉘는 걸 막지
못해 여전히 누수가 남는다.

**수정**: 진짜 독립 관측 단위인 `(matched_zone, date)`를 그룹 키로 쓰는
`group_event` split을 추가해서 비교:

| split_method | macro F1 (대표 조합 기준) |
|---|---|
| random | 1.000 |
| group_segment | 1.000 |
| **group_event** | **0.18 ~ 0.50** |

**최종 채택 모델** (group_event split 기준):
- 강수량: exclude (결측률 79.8%인데 성능 기여는 오히려 마이너스)
- 외삽 세그먼트(zone까지 20km 초과, 390개): exclude
- **accuracy = 0.509, macro F1 = 0.503** (n_train=16,786, n_test=3,651)
- 주요 feature: tide_cm, avg_temp, sea_level_pressure, max_wind_speed, wave_dist_m

## 3. temporal-only vs spatial-only vs full ablation

`kg_risk_grade`가 "계절성"으로 설명되는지 "위치"로 설명되는지 확인하려고
feature를 두 그룹으로 쪼개서 별도 학습 (`data/processed/models/temporal_vs_spatial_ablation.csv`):

| model | features | n_train | n_test | accuracy | macro F1 |
|---|---|---|---|---|---|
| temporal_only | tide_cm + 월/계절 dummy (6개) | 30,523 | 7,947 | 0.246 | 0.239 |
| **spatial_only** | segment_id/zone/sgg_name/lat·lon/nearest_station/*_dist_m (11개) | 30,710 | 8,002 | **0.551** | **0.518** |
| full | 기존 최종 모델 12개 feature | 16,786 | 3,651 | 0.509 | 0.503 |

spatial-only가 temporal-only보다 2.17배 높고 full 모델과도 동급 — 언뜻
"공간 차별화가 존재한다"는 근거로 보였지만, spatial-only에 쓰인
`segment_id`/`matched_zone`이 "어느 zone 소속인가"라는 굵은 신호를 이미
담고 있다는 게 문제였다(zone별 평균 kg 차이가 큼: 위미 4.40kg vs
차귀도 85.15kg). full 모델의 permutation importance 기준으로는
temporal 그룹(기상·파고·조위 실측값) 60.7% : spatial 그룹(거리 feature)
39.3% 비중.

## 4. zone 내부 통제 검증 (spatial 효과의 정체 확인)

spatial-only의 우위가 "zone 소속" 때문인지 "세그먼트 단위 세밀한 위치차"
때문인지 분리 (`data/processed/models/zone_controlled_spatial_check.csv`).

**(1) zone 내부 타깃 분산 분해** — 같은 (zone, date) 안에서 세그먼트 간
`kg_risk_score` 표준편차:

| zone | n_rows | n_dates | 세그먼트 간 표준편차 | 날짜 간 표준편차 |
|---|---|---|---|---|
| 김녕리 | 17,024 | 56 | 0.000000 | 0.0719 |
| 사계리 | 10,098 | 53 | 0.000002 | 0.0517 |
| 위미 | 4,356 | 18 | 0.000000 | 0.0079 |
| 차귀도 | 7,421 | 41 | 0.000000 | 0.2048 |

세그먼트 간 표준편차가 사실상 정확히 0 — 데이터 구조상(2절 참고)
필연적인 결과. 세그먼트 자체는 타깃에 아무 정보도 주지 않고, zone 내부
변동은 전부 날짜(계절) 차이다.

**(2) zone_only vs zone_plus_detail 회귀 비교** (RandomForestRegressor,
`kg_risk_score`, group_event split):

| model | features | R² | RMSE |
|---|---|---|---|
| zone_only | zone 원-핫 4개 | -0.2783 | 0.098 |
| zone_plus_detail | zone 원-핫 + lat/lon/*_dist_m (9개) | -0.2786 | 0.098 |

R² 차이 **-0.0003 — 사실상 0**. 세그먼트 좌표·거리 정보를 추가해도 개선이
전혀 없다(둘 다 R²가 음수인 것도 참고할 점 — zone 고정효과만으로는
완전히 새로운 날짜에 대한 예측이 전체 평균보다도 못하다는 뜻으로,
zone 단위조차 계절 변동을 완전히 설명하진 못함).

## 5. 종합 결론

1. **세그먼트 단위 위험도 지도는 근거가 없다.** 지금 확보된 실측 데이터가
   4개 zone(지점)뿐이라, 세그먼트 1,304개로 세분화해도 실제로 구분되는
   정보는 "이 세그먼트가 4개 zone 중 어디에 속하는가"뿐이다. 3절의
   spatial-only 우위는 이 zone 소속 신호였음이 4절에서 확정됨.
2. **지금 모델은 사실상 zone(4개) 단위의 계절/기상 반응 예측기에 가깝다**
   (accuracy 0.509, macro F1 0.503 — 3-class 무작위 기준선 0.33보다는
   확실히 나음).
3. **다음 단계 제안**: GIS 지도를 세그먼트별로 다르게 칠하는 건 과장이니,
   당장은 zone별 위험도 + 계절 트렌드로 결과를 재구성해서 제시하는 게
   더 정직하다. 세그먼트 단위의 진짜 공간 차별화를 얻으려면 zone 내부에
   여러 실측 지점을 추가로 확보하거나(현재로선 없음), 세그먼트별 물리
   특성(해안 형태, 접근성 등 아직 안 쓴 변수)을 새로 발굴해야 한다.

## 재현 스크립트

- `src/gis/build_segment_features.py` → `data/processed/gis/segment_ai_features.csv`
- `src/models/train_risk_model.py` → `data/processed/models/risk_model_comparison.csv`,
  `data/processed/gis/extrapolated_segments.csv`
- `src/models/ablation_temporal_vs_spatial.py` → `data/processed/models/temporal_vs_spatial_ablation.csv`
- `src/models/zone_controlled_spatial_check.py` → `data/processed/models/zone_controlled_spatial_check.csv`
