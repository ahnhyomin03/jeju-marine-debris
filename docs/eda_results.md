# EDA 결과 요약 (쓰레기+파고+조위+기상 통합 데이터)

- 대상 데이터: `data/processed/debris_weather_joined.csv` (169건, 2008-03-26 ~ 2023-12-05)

## 주요 상관관계 (kg 기준, 절댓값 상위 5개)

| feature | r |
|---|---|
| max_wave_height_m | 0.220 |
| sea_level_pressure | -0.167 |
| avg_temp | 0.157 |
| humidity | 0.154 |
| wave_height_m | 0.143 |

## 지역별 특징

| zone | 평균 kg | 평균 ea | 평균 l |
|---|---|---|---|
| 제주 김녕리 | 39.56 | 278.05 | 963.01 |
| 제주 사계리 | 14.04 | 124.02 | 255.94 |
| 제주 위미 | 4.40 | 216.44 | nan |
| 제주 차귀도 | 85.15 | 647.15 | 759.07 |

쓰레기 발생량(kg 기준)이 가장 높은 지점은 **제주 차귀도**임.

## 계절성

월별 평균 kg가 가장 높은 달은 **7월**임 (풍속·파고와 함께 `docs/images/monthly_trend.png` 참고).

## 결측치 요약

| 변수 | 결측률(%) |
|---|---|
| rainfall | 67.5 |
| l | 53.3 |
| wave_height_m | 30.2 |
| max_wave_height_m | 30.2 |
| avg_temp | 16.0 |
| avg_wind_speed | 16.0 |
| max_wind_speed | 16.0 |
| humidity | 16.0 |
| sea_level_pressure | 16.0 |
| kg | 0.6 |
| ea | 0.6 |
| tide_cm | 0.0 |

## 추천 Feature

### 추천

- `max_wave_height_m`: kg와 상관계수 r=0.220, 결측률 30.2%로 사용 가능
- `sea_level_pressure`: kg와 상관계수 r=-0.167, 결측률 16.0%로 사용 가능
- `avg_temp`: kg와 상관계수 r=0.157, 결측률 16.0%로 사용 가능
- `humidity`: kg와 상관계수 r=0.154, 결측률 16.0%로 사용 가능
- `wave_height_m`: kg와 상관계수 r=0.143, 결측률 30.2%로 사용 가능

### 제외 추천

- `tide_cm`: kg와 상관계수가 약함 (r=0.085)
- `max_wind_speed`: kg와 상관계수가 약함 (r=-0.068)
- `rainfall`: 결측률 67.5%로 높아 사용 시 표본 손실이 큼 (kg와 r=0.059)
- `avg_wind_speed`: kg와 상관계수가 약함 (r=-0.059)

## 향후 AI 모델 설계 방향

- 표본 수가 169건으로 적고, 일부 feature(특히 rainfall)는 결측률이 높아 과적합에 취약함. 추천 feature 위주로 변수 수를 최소화한 baseline 모델부터 시작하는 것이 안전함.
- `docs/decisions.md`에 기록된 대로 파고/조위/관광객 데이터 단독으로는 유의미한 관계를 찾지 못한 전례가 있으므로, feature importance 결과를 성급히 인과관계로 해석하지 않도록 주의.
- baseline은 `src/models/train_baseline_model.py`(Random Forest)이며, 이후 XGBoost/LightGBM과 성능을 비교할 기준선으로 사용.
