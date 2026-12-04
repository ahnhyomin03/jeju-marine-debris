# 제주 해안쓰레기 밀집도 시계열 분석

제주 지역 국가 해안쓰레기 모니터링 데이터(4개 정점: 김녕리·사계리·차귀도·위미)를
바탕으로 계절성·추세 패턴을 분석하고, 해류·파고 데이터를 설명변수로 결합하는 프로젝트.

## 데이터 구조

| 역할 | 출처 | 특징 |
|---|---|---|
| 타겟(종속변수) | 해양수산부 국가 해안쓰레기 모니터링 정보 조회 서비스 (data.go.kr) | 2개월 주기, 제주 4개 지점, 2008~2023 |
| 메인 분석 데이터 | 기상청 기상특보 조회서비스 (data.go.kr) | 특보 발표 이력, 지점코드 184=제주 추정(검증 필요), 발표시각(tmFc)은 YYYYMMDDHHmm 형식(다른 API는 YYYYMMDD) |
| 보조/마스터데이터 | 기상청 예보구역정보 조회서비스 (data.go.kr) | 예보구역코드(regId) 마스터데이터, 다른 API 파라미터 확정용. 제주 관련 해양 세분구역 17건 확인 → [docs/jeju_marine_zones.md](docs/jeju_marine_zones.md) 참고. ⚠️ regId는 기상특보 API의 stnId와 다른 코드 체계 |
| 보조 분석 데이터 | 국가해양관측망 실측 파랑 (data.go.kr) | 파고/파주기/파향 실측값 + 좌표(lat/lon). ⚠️ **2025-01-01 이전 데이터 없음** (2018~2023 해안쓰레기 데이터와 시기 안 겹침, 과거 조인 불가) → [docs/noon_wave_notes.md](docs/noon_wave_notes.md) 참고 |
| 실시간 모니터링용 (과거 조인 불가) | 기상청 해상예보조회 (data.go.kr) | 제주 해역 9개 구역 파고/풍속/날씨 예보. ⚠️ **tmFc 파라미터가 무시되고 항상 최신 예보만 반환됨** — 과거 시점 조회가 아예 불가능해서 2008~2023 해안쓰레기 데이터와 결합 불가. 실시간 대시보드용으로만 사용 → [docs/sea_forecast_notes.md](docs/sea_forecast_notes.md) 참고 |
| 보조/맥락 데이터 | 국립해양조사원 바다누리 해양정보서비스 (khoa.go.kr) | 해류/파고/조류, 실시간+과거 조회 |
| 과거 결합용 (직접 다운로드) | KHOA 해양관측부이 파고 실측 + 조위관측소 조위 실측 (원본 txt, `data/raw/`) | 파고 2015~2025(3개 관측소), 조위 2006~2025(1개 관측소). 169건과 ±3일 윈도우로 결합 → 조위 100%, 파고 69.8% 매칭(⚠️ 차귀도는 전부 2015년 이전이라 파고 매칭 0건). 지점 좌표는 MEIS 지도+Google Places로 정밀 확보(2026-07-05 갱신, 이전 근사치 대비 거리 변화 미미). 회귀분석 결과 설명력 낮음(R² 2~5%) → 아직 예측모델 단계는 아님 → [docs/historical_join_results.md](docs/historical_join_results.md) 참고 |
| 보조 분석 데이터 (직접 준비) | 제주 월별 입도객(관광객) 통계 (원본 csv, `data/raw/`) | 2003.01~2026.04, 169건과 연-월 기준 100% 매칭. ⚠️ **관광객 계절지수·전년동월비 모두 통계적으로 유의한 연관 없음** (p값 0.165~0.985) — 유의했던 건 연도·지점뿐. 관광객 증가 추세(2008~2019 약 3배)와 쓰레기량 감소 추세가 반대 방향으로 움직임 → [docs/regression_results.md](docs/regression_results.md) 참고 |

⚠️ **알아둘 것**
- 해안쓰레기 API는 메타데이터상 "실시간"으로 표기돼 있지만 실측 결과 **2023년 데이터가 최신**임 (2024~2025 없음). 메타데이터 라벨을 그대로 믿지 말 것.
- 제주는 국가 관측망상 **4개 지점만 존재**함. 전체 해안선 대표성에 한계 있음 → 이 프로젝트에서는 "패턴 분석 + 관측 사각지대 문제제기"로 스코프를 잡음 (전역 예측모델 X).

## 폴더 구조

```
├── src/
│   ├── fetch/          # API에서 데이터 수집하는 스크립트
│   ├── analysis/        # 시계열/통계 분석 코드
│   └── utils/           # 공용 함수
├── data/
│   ├── raw/              # API에서 받은 원본 (git 미포함, 각자 로컬 생성)
│   └── processed/        # 정제된 데이터 (git 미포함)
├── notebooks/            # 탐색적 분석용 주피터 노트북
└── docs/                 # 발표자료, 참고문서 등
```

## 시작하기

```bash
git clone <repo-url>
cd jeju-marine-debris
pip install -r requirements.txt
cp .env.example .env
# .env 파일 열어서 본인 API 키 채워넣기 (절대 git에 커밋하지 말 것)
```

데이터 수집:
```bash
python src/fetch/fetch_coastal_debris.py
python src/fetch/fetch_weather_warning.py
python src/fetch/fetch_zone_info.py
python src/fetch/fetch_noon_wave.py
python src/fetch/fetch_sea_forecast.py
```

과거 파고/조위 데이터는 API가 아니라 `data/raw/{관측소명}/` 폴더에 직접
받아둔 원본 txt를 사용함 (각자 로컬에 파일 준비 필요). 통합/결합/분석:
```bash
python src/analysis/load_historical_wave.py     # data/processed/wave_historical_merged.csv
python src/analysis/load_historical_tide.py     # data/processed/tide_historical_merged.csv
python src/analysis/join_debris_ocean_data.py    # data/processed/debris_ocean_joined.csv
python src/analysis/plot_debris_ocean_scatter.py # docs/images/debris_ocean_scatter.png
python src/analysis/regression_debris_ocean.py
```

관광객 유입량 결합 분석도 마찬가지로 `data/raw/jeju_marine_debris_FINAL.csv`,
`data/raw/jeju_visitor_monthly_2003_2026.csv` 원본 csv를 직접 준비해야 함:
```bash
python src/analysis/regression_analysis.py
# data/processed/debris_visitor_joined.csv, docs/images/visitor_eda_*.png 생성
```

## API 키 발급

1. **해안쓰레기 데이터**: [data.go.kr](https://www.data.go.kr/data/15114321/openapi.do) 회원가입 → 활용신청 → 마이페이지에서 Decoding 키 확인
2. **기상특보 데이터**: [data.go.kr](https://www.data.go.kr/data/15000415/openapi.do) 회원가입 → 활용신청 → 마이페이지에서 Decoding 키 확인
3. **예보구역정보 데이터**: data.go.kr에서 "기상청 예보구역정보 조회서비스" 검색 → 활용신청 → 마이페이지에서 Decoding 키 확인 (같은 계정 키를 재사용 가능한지 불확실해 `.env`에는 별도 변수로 분리해둠)
4. **실측 파랑 데이터**: data.go.kr에서 "국가해양관측망 실측 파랑" 검색 → 활용신청 → 마이페이지에서 Decoding 키 확인 (같은 계정 키 재사용 가능, API별 승인 필요해서 변수는 분리)
5. **해상예보조회 데이터**: data.go.kr에서 "기상청 단기예보 통보문 조회서비스" 검색 → 활용신청 → 마이페이지에서 Decoding 키 확인 (같은 계정 키 재사용 가능, API별 승인 필요해서 변수는 분리)
6. **해류/조류 데이터**: [khoa.go.kr/oceangrid](https://www.khoa.go.kr/oceangrid/) 별도 회원가입 → API 키 발급

각자 발급받은 키는 본인 `.env`에만 넣고, 절대 코드나 커밋 메시지에 직접 쓰지 않기.

## 협업 규칙 (제안)

- 브랜치: `feature/기능명` 형태로 만들어서 작업 후 PR
- 데이터 파일(`data/raw`, `data/processed`)은 용량 크면 git에 안 올리고 각자 로컬에서 스크립트로 재생성
- 노트북은 커밋 전에 출력 결과 정리 (`Kernel > Restart & Clear Output`)

## Contributors

- **전부강 (GitHub: 6uk4ng)**: 모니터링 정점 좌표·해안 법선 보정(`src/gis/calibrate.py`), 초기 해안선 지도(`coastline_map.html`)
- **안효민**: 데이터 분석, 최적화 시뮬레이션, 계절성 분석, 모바일 웹앱(`app/`)

2인 팀 프로젝트로 시작해 이후 안효민이 단독으로 확장했습니다.
