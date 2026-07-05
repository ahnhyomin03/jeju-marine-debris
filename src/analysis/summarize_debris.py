"""
제주 해안쓰레기 데이터 기초 요약: 지점별/연도별 집계.
실행: python -m src.analysis.summarize_debris (프로젝트 루트에서)
"""

import pandas as pd
from src.fetch.fetch_coastal_debris import fetch_coastal_debris


def summarize(zone_name: str = "제주"):
    records = fetch_coastal_debris(zone_name=zone_name)
    df = pd.DataFrame(records)

    # 숫자형 컬럼 변환 (빈 문자열은 NaN 처리)
    for col in ["people", "ea", "kg", "l"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    print("=== 지점별 건수 ===")
    print(df["zone"].value_counts())

    print("\n=== 연도별 건수 ===")
    print(df["year"].value_counts().sort_index())

    print("\n=== 지점별 평균 수거량(kg) ===")
    print(df.groupby("zone")["kg"].mean())

    return df


if __name__ == "__main__":
    summarize()
