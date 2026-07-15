"""
제주시_읍면동별_월별_해양쓰레기_수거현황.csv 기반 추세 분석 (참고용, 신규 - 2026-07-15).

제주시가 직접 제공한 CSV(`data/raw/jejusi/`, 2020~2026 월별 톤수, 14개 읍면동)로
아래 두 가지를 분석한다:
  1. 구좌읍(=김녕리 zone)·한경면(=차귀도 zone)의 월별 계절성 - 성수기/비수기가
     있는지, 있다면 어느 달인지.
  2. 제주시 전체(소계) 2020~2026 연도별 총 수거량 추세.

⚠️ 이 분석 결과는 **지금 당장 스케줄링에 반영하지 않는다.** generate_recommendation.py의
라운드별 방문일 배정은 여전히 risk_score 기반 우선순위만 쓴다 - 계절성을 "월별
가중치"로 스케줄링에 실제로 반영하려면 별도 설계/검증이 필요하다는 게 이 모듈의
결론이다(요청서 원문: "지금 당장 반영은 안 해도 되고, 분석 결과만 리포트에").

2026년은 CSV에 4월(구좌 기준)까지만 데이터가 있어 "현재진행형" 연도다 - 연도별
총량 추세·계절성 계산 모두에서 2026년은 참고용으로만 표시하고 완결 연도(2020~2025)
평균 계산에서는 제외한다.
"""

from pathlib import Path

import pandas as pd

RAW_CSV = Path("data/raw/jejusi/제주시_읍면동별_월별_해양쓰레기_수거현황.csv")
MONTH_COLS = [f"{m}월" for m in range(1, 13)]
COMPLETE_YEARS = range(2020, 2026)  # 2020~2025 (2026 제외 - 현재진행형)


def load_myeon_monthly(csv_path: Path = RAW_CSV) -> pd.DataFrame:
    """CSV 로드 + 월별 컬럼을 숫자로 정규화("-"는 결측 0건으로 보지 않고 NaN 처리)."""
    df = pd.read_csv(csv_path, encoding="utf-8-sig")
    for col in MONTH_COLS + ["계"]:
        df[col] = pd.to_numeric(
            df[col].astype(str).str.replace(",", "", regex=False).replace("-", pd.NA).replace("nan", pd.NA),
            errors="coerce",
        )
    return df


def compute_myeon_seasonality(df: pd.DataFrame, myeon: str, years=COMPLETE_YEARS) -> dict:
    """myeon(예: '구좌', '한경')의 완결 연도(기본 2020~2025) 월별 수거량을 합산해
    월별 비중(%)을 계산 - 특정 달에 몰리는 계절성이 있는지 확인.

    ⚠️ 연도별로 성수기 달이 다를 수 있어(예: 태풍철 vs 여름 관광철) 연도를 합산한
    "평균적 계절성"만 본다 - 연도별 개별 패턴은 이 함수 하나로는 안 보인다."""
    rows = df[(df["읍면동"] == myeon) & (df["연도"].isin(years))]
    month_totals = rows[MONTH_COLS].sum(skipna=True)
    total = month_totals.sum()
    share = (month_totals / total * 100).round(1) if total else month_totals * 0
    return {
        "myeon": myeon,
        "years_used": list(years),
        "monthly_share_pct": share.to_dict(),
        "peak_month": share.idxmax(),
        "peak_share_pct": float(share.max()),
        "trough_month": share.idxmin(),
        "trough_share_pct": float(share.min()),
        # 성수기/비수기 격차가 클수록 "계절성이 뚜렷하다"는 근사 지표.
        # 월별 균등 분배라면 각 달 100/12≈8.3% - 그 대비 몇 배인지로 판단.
        "peak_to_uniform_ratio": round(float(share.max()) / (100 / 12), 2),
    }


def compute_citywide_yearly_trend(df: pd.DataFrame) -> pd.DataFrame:
    """제주시 전체(소계) 연도별 총 수거량(톤) 추세. 2026년은 참고용으로 포함하되
    현재진행형(연 누계 아님)이라는 걸 호출부에서 표시해야 한다."""
    subtotal = df[(df["행정시"] == "제주시") & (df["읍면동"] == "소계")][["연도", "계"]]
    return subtotal.sort_values("연도").reset_index(drop=True)


def summarize() -> dict:
    """리포트용 요약 dict - generate_recommendation.py가 그대로 문장/표로 렌더링."""
    df = load_myeon_monthly()
    gimnyeong = compute_myeon_seasonality(df, "구좌")
    hangyeong = compute_myeon_seasonality(df, "한경")
    yearly = compute_citywide_yearly_trend(df)
    return {
        "gimnyeong_seasonality": gimnyeong,
        "hangyeong_seasonality": hangyeong,
        "yearly_trend": yearly,
    }


if __name__ == "__main__":
    result = summarize()
    print("구좌읍(김녕리 zone) 계절성:", result["gimnyeong_seasonality"])
    print("한경면(차귀도 zone) 계절성:", result["hangyeong_seasonality"])
    print("제주시 전체 연도별 총량:")
    print(result["yearly_trend"].to_string(index=False))
