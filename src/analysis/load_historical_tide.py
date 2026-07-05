"""
KHOA 제주 조위관측소 과거 실측 조위 데이터 통합 (2006~2025).
data/raw/제주 조위관측소 폴더의 연도별 원본 txt를 합쳐서
data/processed/tide_historical_merged.csv로 저장.

관측소 위치: 위도 33.5275, 경도 126.543056 (제주시 인근, 원본 파일
헤더 기준 - 연도별로 좌표 변화 없음, 파고 관측소들과 달리 안정적).

주의: 이 관측소의 유의파고/최대파고 컬럼은 실측 결과 전부 "-"(결측)임 -
조위관측소는 파고 센서가 없거나 운용하지 않는 것으로 보임. 파고는 이
데이터로 얻을 수 없고 조위(tide_cm)만 유효함 (load_historical_wave.py의
3개 관측소 데이터를 따로 써야 함).
"""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.utils.parse_ocean_txt import load_station_folder

FOLDER = "data/raw/제주 조위관측소"
STATION_NAME = "제주조위관측소"
OUTPUT_PATH = "data/processed/tide_historical_merged.csv"


def load_all_tide_data():
    return load_station_folder(FOLDER, STATION_NAME)


if __name__ == "__main__":
    merged = load_all_tide_data()
    merged = merged.sort_values("datetime").reset_index(drop=True)
    merged.to_csv(OUTPUT_PATH, index=False, encoding="utf-8-sig")
    print(f"총 {len(merged)}행 → {OUTPUT_PATH} 저장 완료")
    print(f"기간: {merged['datetime'].min()} ~ {merged['datetime'].max()}")
    print(f"조위(tide_cm) 결측률: {merged['tide_cm'].isna().mean():.2%}")
    print(f"유의파고(wave_height_m) 결측률: {merged['wave_height_m'].isna().mean():.2%}")
    print(f"관측소 좌표: lat={merged['station_lat'].iloc[0]}, lon={merged['station_lon'].iloc[0]}")
