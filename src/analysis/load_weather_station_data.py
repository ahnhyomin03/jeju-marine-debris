"""
제주특별자치도 종관기상관측(ASOS) 일별 데이터 통합 (2000~2022, 제주/고산/성산/서귀포).
data/raw/제주특별자치도_종관기상관측 데이터_20221130.csv를 읽어서 컬럼명을
영문 snake_case로 정리한 뒤 data/processed/weather_historical_merged.csv로 저장.

주의: 원본 컬럼 중 일부(일강수량 등)는 결측치 비율이 높음 - 무강수일이
공란으로 기록됐는지 센서 결측인지 원본만으로는 구분 불가하므로, 다른
관측 데이터(load_historical_wave.py 등)와 동일하게 임의로 0을 채우지 않고
NaN 그대로 유지함.
"""

import sys
import os
from pathlib import Path

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

RAW_CSV = Path("data/raw/제주특별자치도_종관기상관측 데이터_20221130.csv")
OUTPUT_PATH = Path("data/processed/weather_historical_merged.csv")

# 원본(한글) 컬럼명 -> 영문 snake_case
COLUMN_MAP = {
    "측정 일자": "date",
    "정점명": "station",
    "평균기온": "avg_temp",
    "평균풍속": "avg_wind_speed",
    "최대풍속": "max_wind_speed",
    "최대 풍속 풍향": "max_wind_direction",
    "일강수량": "rainfall",
    "평균상대습도": "humidity",
    "평균 해면기압": "sea_level_pressure",
}

NUMERIC_COLUMNS = [
    "avg_temp",
    "avg_wind_speed",
    "max_wind_speed",
    "max_wind_direction",
    "rainfall",
    "humidity",
    "sea_level_pressure",
]


def load_weather_data() -> pd.DataFrame:
    df = pd.read_csv(RAW_CSV, encoding="utf-8-sig")
    df = df[list(COLUMN_MAP.keys())].rename(columns=COLUMN_MAP)

    df["date"] = pd.to_datetime(df["date"], format="mixed", errors="coerce")
    for col in NUMERIC_COLUMNS:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    return df


if __name__ == "__main__":
    weather = load_weather_data()
    weather = weather.sort_values(["station", "date"]).reset_index(drop=True)
    weather.to_csv(OUTPUT_PATH, index=False, encoding="utf-8-sig")

    print(f"총 {len(weather)}행 → {OUTPUT_PATH} 저장 완료")
    print(f"날짜 범위: {weather['date'].min()} ~ {weather['date'].max()}")
    print(f"관측소 개수: {weather['station'].nunique()}개 ({', '.join(sorted(weather['station'].unique()))})")
    print("\n컬럼별 결측치 개수:")
    print(weather[NUMERIC_COLUMNS].isna().sum())
