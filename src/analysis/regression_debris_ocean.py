"""
join_debris_ocean_data.py 결과에 파고(wave_height_m)+조위(tide_cm)를 설명변수로,
쓰레기량(ea/kg/l)을 종속변수로 하는 다중회귀(OLS) 시도.

표본 30건 미만인 타겟은 회귀분석 없이 표본부족으로 건너뜀
(min 30건 기준은 프로젝트 요구사항).
"""

import pandas as pd
import statsmodels.api as sm

INPUT_CSV = "data/processed/debris_ocean_joined.csv"
MIN_SAMPLE = 30


def run_regression(target: str, df: pd.DataFrame):
    sub = df[["wave_height_m", "tide_cm", target]].dropna()
    print(f"=== target={target}, n={len(sub)} ===")
    if len(sub) < MIN_SAMPLE:
        print(f"  표본 {MIN_SAMPLE}건 미만 ({len(sub)}건) - 회귀 분석 스킵")
        return None
    X = sm.add_constant(sub[["wave_height_m", "tide_cm"]])
    y = sub[target]
    model = sm.OLS(y, X).fit()
    print(model.summary())
    return model


if __name__ == "__main__":
    df = pd.read_csv(INPUT_CSV, parse_dates=["date"])
    for target in ("ea", "kg", "l"):
        run_regression(target, df)
        print()
