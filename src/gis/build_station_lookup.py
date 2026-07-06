"""
기상관측소(ASOS)·파고관측소(해양관측부이)·조위관측소 좌표를 하나의 통합 테이블로
정리해서 data/processed/gis/stations.csv로 저장.

기상관측소 좌표는 이미 확인된 값이라 하드코딩하고, 파고/조위관측소 좌표는
data/raw/<관측소명>/*.txt 원본 파일 헤더(관측소명:/위도:/경도:)에서 직접 파싱함
(연도별 파일마다 헤더가 동일하게 반복되므로 폴더당 아무 파일이나 하나만 읽으면 됨).
"""

import sys
import os
from pathlib import Path
from typing import Dict, List

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

OUTPUT_CSV = Path("data/processed/gis/stations.csv")

# 종관기상관측(ASOS) 지점 좌표 - load_weather_station_data.py가 다루는 4개 관측소
WEATHER_STATIONS = [
    {"station_name": "제주", "lat": 33.51411, "lon": 126.52969},
    {"station_name": "고산", "lat": 33.29382, "lon": 126.16283},
    {"station_name": "성산", "lat": 33.38677, "lon": 126.88020},
    {"station_name": "서귀포", "lat": 33.24616, "lon": 126.56530},
]

# 해양관측부이(파고관측소) 원본 데이터 폴더
WAVE_DIRS = [
    Path("data/raw/제주남부"),
    Path("data/raw/중문해수욕장"),
    Path("data/raw/제주해협"),
]

# 조위관측소 원본 데이터 폴더
TIDE_DIRS = [
    Path("data/raw/제주 조위관측소"),
]


def _find_header_txt(dir_path: Path) -> Path:
    """폴더 안에서 관측소명/위도/경도 헤더가 있는 정상 원본 txt 파일 하나를 찾는다.
    (data%2F... 형태의 파일명은 별도로 섞여 들어온 손상 파일이라 제외)"""
    candidates = sorted(
        p for p in dir_path.glob("*.txt") if "%2F" not in p.name
    )
    if not candidates:
        raise FileNotFoundError(f"{dir_path}에서 원본 txt 파일을 찾지 못함")
    return candidates[0]


def parse_station_header(txt_path: Path) -> Dict[str, object]:
    """원본 txt 파일 첫 줄들의 '관측소명:', '위도:', '경도:' 헤더를 파싱."""
    fields = {}
    with txt_path.open(encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line or ":" not in line:
                break
            key, _, value = line.partition(":")
            fields[key.strip()] = value.strip()

    return {
        "station_name": fields["관측소명"],
        "lat": float(fields["위도"]),
        "lon": float(fields["경도"]),
    }


def build_weather_stations() -> List[Dict[str, object]]:
    return [{"station_type": "weather", **s} for s in WEATHER_STATIONS]


def build_wave_stations() -> List[Dict[str, object]]:
    stations = []
    for dir_path in WAVE_DIRS:
        info = parse_station_header(_find_header_txt(dir_path))
        stations.append({"station_type": "wave", **info})
    return stations


def build_tide_stations() -> List[Dict[str, object]]:
    stations = []
    for dir_path in TIDE_DIRS:
        info = parse_station_header(_find_header_txt(dir_path))
        stations.append({"station_type": "tide", **info})
    return stations


def build_station_table() -> pd.DataFrame:
    rows = build_weather_stations() + build_wave_stations() + build_tide_stations()
    return pd.DataFrame(rows, columns=["station_type", "station_name", "lat", "lon"])


def main() -> None:
    stations = build_station_table()

    print("=== 관측소 통합 테이블 ===")
    print(stations.to_string(index=False))
    print("\n관측소 종류별 개수:")
    print(stations["station_type"].value_counts())

    OUTPUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    stations.to_csv(OUTPUT_CSV, index=False, encoding="utf-8-sig")
    print(f"\n→ {OUTPUT_CSV} 저장 완료 (총 {len(stations)}개 관측소)")


if __name__ == "__main__":
    main()
