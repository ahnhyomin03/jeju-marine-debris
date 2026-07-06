"""
해안쓰레기+파고+조위 결합 데이터(join_debris_ocean_data.py 결과물)에 제주
종관기상관측(load_weather_station_data.py 결과물) 데이터를 날짜 기준으로
추가 결합.

관측소 매칭 방식: 쓰레기 모니터링 지점(김녕리·사계리·차귀도·위미)과 기상
관측소(제주·고산·성산·서귀포) 간 지점별 최근접 매칭은 하지 않음 - 종관기상
관측소는 파고/조위 관측소와 달리 지점 단위가 아니라 제주도 전역의 광역
기상 특성을 대표하는 데이터이므로, 4개 관측소의 날짜별 평균("제주 전역
일평균")을 구해 모든 지점에 동일하게 결합함.
"""

import sys
import os
from pathlib import Path

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.analysis.load_weather_station_data import load_weather_data, NUMERIC_COLUMNS

DEBRIS_OCEAN_CSV = Path("data/processed/debris_ocean_joined.csv")
OUTPUT_CSV = Path("data/processed/debris_weather_joined.csv")


def build_island_wide_daily_avg() -> tuple[pd.DataFrame, int]:
    """관측소 4곳의 날짜별 평균("제주 전역 일평균")을 구해 반환."""
    weather = load_weather_data()
    station_count = weather["station"].nunique()
    daily_avg = weather.groupby("date")[NUMERIC_COLUMNS].mean().reset_index()
    daily_avg["weather_match_n"] = weather.groupby("date")["station"].count().values
    return daily_avg, station_count


def join_all(daily_avg: pd.DataFrame) -> pd.DataFrame:
    debris_ocean = pd.read_csv(DEBRIS_OCEAN_CSV, parse_dates=["date"])
    merged = debris_ocean.merge(daily_avg, on="date", how="left")
    return merged


if __name__ == "__main__":
    daily_avg, station_count = build_island_wide_daily_avg()

    result = join_all(daily_avg)
    result.to_csv(OUTPUT_CSV, index=False, encoding="utf-8-sig")

    total = len(result)
    print(f"=== 쓰레기+파고+조위+기상 결합 결과 (총 {total}건) ===")
    print(f"날짜 범위: {result['date'].min()} ~ {result['date'].max()}")
    print(f"기상 관측소 개수: {station_count}개")
    print("\n컬럼별 결측치 개수:")
    print(result[NUMERIC_COLUMNS].isna().sum())
    print(f"\n→ {OUTPUT_CSV} 저장 완료")
