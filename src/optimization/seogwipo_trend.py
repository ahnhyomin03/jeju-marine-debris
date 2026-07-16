"""
서귀포시_읍면동별_월별_해양쓰레기_수거량_2024-2026_.csv 기반 계절성 분석 (신규, 2026-07-16).

서귀포시가 직접 제공한 CSV(`data/raw/seogwipo/`, 2024~2026 월별 톤수, 12개 읍면동)로
사계리(=안덕면 zone)·위미(=남원읍 zone)의 월별 계절성을 분석하고, jejusi_trend.py에서
이미 나온 구좌읍(김녕리)·한경면(차귀도) 결과("겨울철 1~2월 피크, 성수기/균등분배
2.5~2.7배")와 나란히 비교한다. 이게 이 모듈의 핵심 검증 포인트다 - 지리적으로 다른
두 지자체(제주시=북/서쪽, 서귀포시=남쪽)에서 같은 계절 패턴이 재현되는지 확인해서:
  - 같으면: "제주 전역 공통 계절 패턴"이라는 더 강한 결론으로 쓸 수 있다(서로 다른
    지자체 2곳에서 재현됐으니까).
  - 다르면(예: 남쪽은 여름 태풍철 피크 등): 그 자체로 흥미로운 지역차 발견이라
    있는 그대로 기록한다.

⚠️ 표본 한계: 구좌읍·한경면은 완결 연도가 2020~2025(6개년)이지만, 이 CSV는 완결
연도가 2024~2025(2개년)뿐이다 - 제주시 쪽보다 표본이 짧다. 2026년은 6월까지만
있어(7~12월 결측) jejusi_trend.py와 동일한 방침으로 완결 연도 집계에서 제외하고,
대신 "같은 달끼리(1~6월)" 2024/2025와 직접 비교하는 참고용 체크로 별도 처리한다 -
관측 개월 수가 연도마다 다른 채로 그냥 합산하면 개월 수가 많은 달(예: 1월)의
비중(%)이 개월 수가 적은 달(예: 12월)보다 유리하게 부풀려지는 편향이 생기기 때문이다.

이 분석 결과도 jejusi_trend.py와 마찬가지로 지금 당장 스케줄링에 반영하지 않는다.
"""

from pathlib import Path

import pandas as pd

from src.optimization.jejusi_trend import MONTH_COLS, compute_myeon_seasonality

RAW_CSV = Path("data/raw/seogwipo/서귀포시_읍면동별_월별_해양쓰레기_수거량_2024-2026_.csv")
CITYWIDE_ANNUAL_CSV = Path("data/raw/seogwipo/서귀포시_연도별_해양쓰레기_수거현황_2019-2023_.csv")
COMPLETE_YEARS = (2024, 2025)  # 2026 제외 - 6월까지만 있어 현재진행형(jejusi_trend.py와 동일 방침)
PARTIAL_YEAR = 2026
PARTIAL_YEAR_MONTHS = range(1, 7)  # 2026년에 실제로 존재하는 달(1~6월)


def load_myeon_monthly(csv_path: Path = RAW_CSV) -> pd.DataFrame:
    """CSV 로드 + 월별 컬럼을 숫자로 정규화("-"·빈칸은 NaN 처리 - jejusi_trend.load_myeon_monthly와 동일 방식)."""
    df = pd.read_csv(csv_path, encoding="utf-8-sig")
    for col in MONTH_COLS:
        df[col] = pd.to_numeric(
            df[col].astype(str).str.replace(",", "", regex=False).replace("-", pd.NA).replace("nan", pd.NA),
            errors="coerce",
        )
    return df


def load_citywide_annual(csv_path: Path = CITYWIDE_ANNUAL_CSV) -> pd.DataFrame:
    """서귀포시_연도별_해양쓰레기_수거현황_2019-2023_.csv 로드 - 읍면동 구분이 없는 서귀포시
    전체 통합 연간 총톤수. ⚠️ zone별 계산에는 쓰지 않는다 - 참고용 문맥(연도별 총량 추세)으로만
    리포트에 인용한다."""
    df = pd.read_csv(csv_path, encoding="utf-8-sig")
    df["수거량(톤)"] = pd.to_numeric(
        df["수거량(톤)"].astype(str).str.replace(",", "", regex=False), errors="coerce"
    )
    return df.sort_values("연도").reset_index(drop=True)


def compute_partial_year_same_month_check(df: pd.DataFrame, myeon: str) -> dict:
    """2026년(1~6월만 존재)과 2024·2025년의 같은 달을 나란히 비교 - 완결 연도 집계에
    합산하지 않고 "겨울(1~2월)이 여름(6월)보다 확실히 높은가"만 별도로 체크하는
    용도. 편향 없이 봄/여름 초입까지의 패턴이 반복되는지 보는 참고용 sanity check다."""
    rows = df[(df["읍면동"] == myeon) & (df["연도"].isin((*COMPLETE_YEARS, PARTIAL_YEAR)))]
    by_year = {}
    for year in (*COMPLETE_YEARS, PARTIAL_YEAR):
        year_row = rows[rows["연도"] == year]
        if year_row.empty:
            continue
        r = year_row.iloc[0]
        by_year[year] = {
            f"{m}월": (None if pd.isna(r[f"{m}월"]) else float(r[f"{m}월"])) for m in PARTIAL_YEAR_MONTHS
        }
    return by_year


def summarize() -> dict:
    """리포트용 요약 dict - generate_recommendation.py가 그대로 문장/표로 렌더링."""
    df = load_myeon_monthly()
    sagye = compute_myeon_seasonality(df, "안덕면", years=COMPLETE_YEARS)
    wimi = compute_myeon_seasonality(df, "남원읍", years=COMPLETE_YEARS)
    sagye_same_month = compute_partial_year_same_month_check(df, "안덕면")
    wimi_same_month = compute_partial_year_same_month_check(df, "남원읍")
    citywide_annual = load_citywide_annual()
    return {
        "sagye_seasonality": sagye,
        "wimi_seasonality": wimi,
        "sagye_same_month_check": sagye_same_month,
        "wimi_same_month_check": wimi_same_month,
        "citywide_annual_2019_2023": citywide_annual,
    }


if __name__ == "__main__":
    result = summarize()
    print("사계리(안덕면 zone) 계절성:", result["sagye_seasonality"])
    print("위미(남원읍 zone) 계절성:", result["wimi_seasonality"])
    print("사계리 연도별 1~6월 비교(2026 참고 포함):", result["sagye_same_month_check"])
    print("위미 연도별 1~6월 비교(2026 참고 포함):", result["wimi_same_month_check"])
    print("서귀포시 전체 연도별 총톤수(2019~2023, zone별 계산에는 미사용):")
    print(result["citywide_annual_2019_2023"].to_string(index=False))
