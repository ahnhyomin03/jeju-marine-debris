"""
build_coastline_segments.py 결과물인 해안선 Segment centroid
(data/gis/jeju_coastline_centroids.csv, 1,304개)마다 build_station_lookup.py가
만든 관측소 테이블(data/processed/gis/stations.csv)에서 station_type별
최근접 관측소(기상/파고/조위)를 찾아 붙인 뒤
data/processed/gis/jeju_coastline_features.csv로 저장.

최근접 탐색은 scipy.spatial.cKDTree를 쓰되, 위경도를 그대로 유클리드 거리로
비교하면 위도에 따라 경도 1도의 실제 거리가 달라져 왜곡이 생긴다. 이 프로젝트
환경에는 EPSG:5186 변환에 필요한 pyproj/geopandas가 설치돼 있지 않아(PROJ
바이너리 부재로 설치 실패), 대신 위경도를 단위구 위의 3차원 직교좌표(x, y, z)로
바꿔 cKDTree를 적용한다. 이 방식은 유클리드(직선) 최근접 이웃 탐색이 그대로
대권거리(great-circle distance) 최근접 탐색과 동일해지는 표준적인 방법이라
haversine 공식을 쓰는 것과 동등한 정확도를 낸다.
"""

import sys
import os
from pathlib import Path
from typing import List, Tuple

import numpy as np
import pandas as pd
import matplotlib
from scipy.spatial import cKDTree

matplotlib.use("Agg")
import matplotlib.pyplot as plt

matplotlib.rcParams["font.family"] = "AppleGothic"
matplotlib.rcParams["axes.unicode_minus"] = False

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

# build_coastline_segments.py는 기본적으로 data/processed/gis에 결과를 저장하도록
# 짜여 있지만, 실제로는 data/gis에 이미 생성돼 있어 그 경로를 그대로 사용
CENTROIDS_CSV = Path("data/gis/jeju_coastline_centroids.csv")
STATIONS_CSV = Path("data/processed/gis/stations.csv")
OUTPUT_CSV = Path("data/processed/gis/jeju_coastline_features.csv")
IMG_DIR = Path("docs/images")

STATION_TYPES = ["weather", "wave", "tide"]

EARTH_RADIUS_M = 6_371_000.0
WARN_DIST_KM = 30.0  # 최근접 관측소까지 거리가 이보다 멀면 경고 출력


def load_centroids() -> pd.DataFrame:
    return pd.read_csv(CENTROIDS_CSV, encoding="utf-8-sig")


def load_stations() -> pd.DataFrame:
    return pd.read_csv(STATIONS_CSV, encoding="utf-8-sig")


def latlon_to_xyz(lat_deg: np.ndarray, lon_deg: np.ndarray) -> np.ndarray:
    lat = np.radians(lat_deg)
    lon = np.radians(lon_deg)
    x = EARTH_RADIUS_M * np.cos(lat) * np.cos(lon)
    y = EARTH_RADIUS_M * np.cos(lat) * np.sin(lon)
    z = EARTH_RADIUS_M * np.sin(lat)
    return np.column_stack([x, y, z])


def chord_to_great_circle(chord_m: np.ndarray) -> np.ndarray:
    ratio = np.clip(chord_m / (2 * EARTH_RADIUS_M), -1.0, 1.0)
    return 2 * EARTH_RADIUS_M * np.arcsin(ratio)


def find_nearest(
    centroids: pd.DataFrame, stations: pd.DataFrame, station_type: str
) -> Tuple[np.ndarray, np.ndarray]:
    sub = stations[stations["station_type"] == station_type].reset_index(drop=True)
    if sub.empty:
        raise ValueError(f"station_type='{station_type}'에 해당하는 관측소가 없음")

    tree = cKDTree(latlon_to_xyz(sub["lat"].values, sub["lon"].values))
    centroid_xyz = latlon_to_xyz(centroids["lat"].values, centroids["lon"].values)
    chord_dist, idx = tree.query(centroid_xyz, k=1)

    nearest_name = sub["station_name"].values[idx]
    dist_m = chord_to_great_circle(chord_dist)
    return nearest_name, dist_m


def map_all_station_types(centroids: pd.DataFrame, stations: pd.DataFrame) -> pd.DataFrame:
    result = centroids.copy()
    for station_type in STATION_TYPES:
        nearest_name, dist_m = find_nearest(centroids, stations, station_type)
        result[f"nearest_{station_type}_station"] = nearest_name
        result[f"{station_type}_dist_m"] = dist_m
    return result


def print_distribution(df: pd.DataFrame) -> None:
    print("=== 관측소별 매핑 분포 및 거리 검증 ===")
    for station_type in STATION_TYPES:
        name_col = f"nearest_{station_type}_station"
        dist_col = f"{station_type}_dist_m"

        print(f"\n[{station_type}] 관측소별 매핑된 세그먼트 수:")
        print(df[name_col].value_counts().to_string())

        dist = df[dist_col]
        print(
            f"[{station_type}] 거리(m) 분포: "
            f"min={dist.min():.0f}, mean={dist.mean():.0f}, max={dist.max():.0f}"
        )

        n_far = int((dist > WARN_DIST_KM * 1000).sum())
        if n_far > 0:
            print(
                f"경고: [{station_type}] 최근접 관측소까지 거리가 {WARN_DIST_KM:.0f}km를 "
                f"초과하는 세그먼트 {n_far}개 있음"
            )


def plot_station_mapping(df: pd.DataFrame) -> None:
    fig, axes = plt.subplots(1, len(STATION_TYPES), figsize=(6 * len(STATION_TYPES), 6))
    titles = {"weather": "기상관측소", "wave": "파고관측소", "tide": "조위관측소"}

    for ax, station_type in zip(axes, STATION_TYPES):
        name_col = f"nearest_{station_type}_station"
        for name, sub in df.groupby(name_col):
            ax.scatter(sub["lon"], sub["lat"], s=6, label=name)
        ax.set_title(f"{titles[station_type]} 최근접 매핑")
        ax.set_aspect("equal")
        ax.legend(fontsize=7, markerscale=2, loc="best")

    plt.tight_layout()
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    plt.savefig(IMG_DIR / "station_mapping.png", dpi=120)
    plt.close(fig)


def main() -> None:
    centroids = load_centroids()
    stations = load_stations()

    result = map_all_station_types(centroids, stations)

    print_distribution(result)
    plot_station_mapping(result)

    OUTPUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(OUTPUT_CSV, index=False, encoding="utf-8-sig")
    print(f"\n→ {OUTPUT_CSV} 저장 완료 ({len(result)}건)")
    print(f"→ {IMG_DIR / 'station_mapping.png'} 저장 완료")


if __name__ == "__main__":
    main()
