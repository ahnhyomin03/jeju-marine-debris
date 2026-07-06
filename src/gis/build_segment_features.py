"""
세그먼트 단위 AI 입력 Feature 테이블 생성 (시계열 Join).

data/gis/jeju_coastline_features.csv (1,304개 해안선 세그먼트 - 관측소 최근접
매핑, map_nearest_stations.py 결과물)에 관측소별 시계열(기상/파고/조위)과
기존 해양쓰레기 수거량(zone 단위 타겟, debris_weather_joined.csv)을 결합해서
data/processed/gis/segment_ai_features.csv를 만든다.

출력 컬럼:
  - segment_id, sgg_name, length_m, lon, lat
  - nearest_weather_station, weather_dist_m
  - nearest_wave_station, wave_dist_m
  - nearest_tide_station, tide_dist_m
  - matched_zone, zone_dist_km              (세그먼트 -> 기존 쓰레기 모니터링 zone 매핑)
  - date
  - avg_temp, avg_wind_speed, max_wind_speed, max_wind_direction,
    rainfall, humidity, sea_level_pressure          (baseline: 최근접 관측소 1개)
  - avg_temp_idw, avg_wind_speed_idw, max_wind_speed_idw, max_wind_direction_idw,
    rainfall_idw, humidity_idw, sea_level_pressure_idw  (거리역가중 4관측소 혼합)
  - wave_height_m, max_wave_height_m         (최근접 파고관측소, 일평균)
  - tide_cm                                  (조위 - 세그먼트 무관, 날짜 단위 공통값)
  - ea, kg, l                                (타겟 - 세그먼트가 속한 zone의 실측값 그대로 복제)
  - kg_risk_score                            (0~1, target 테이블 kg 분포 기준 min-max)
  - kg_risk_grade                            (Low/Medium/High, target 테이블 kg 분위수 3분할 기준)

세그먼트-zone 매핑: 세그먼트 centroid에서 기존 국가 해안쓰레기 모니터링 4개
zone의 대표좌표(join_debris_ocean_data.py의 DEBRIS_SITE_COORDS, MEIS+Google
Places 지오코딩 기준)까지 haversine 거리를 계산해 가장 가까운 zone을 그대로
배정한다(최근접 좌표 방식). 같은 zone에 배정된 모든 세그먼트는 그 zone에서
실측된 kg/ea/l 값을 동일 날짜에 대해 그대로 공유한다 - 국가 해안쓰레기
모니터링이 한 지점이 아니라 그 부근 해안 구간 전체를 대상으로 한 조사이기
때문. 즉 최종 테이블은 (세그먼트 x 그 세그먼트가 속한 zone의 실측 이벤트)
long-format이며, zone당 실측 이벤트 수 x 그 zone에 배정된 세그먼트 수만큼
행이 생긴다.

기상 IDW: 세그먼트가 4개 기상관측소 중 하나에만 최근접 매핑되는데
(jeju_coastline_features.csv의 weather_dist_m 기준 일부는 30km 이상 떨어져
대표성이 떨어질 수 있음) 4개 관측소 값을 거리 역제곱가중(1/dist^2)으로
혼합한 버전을 baseline과 나란히 만들어 모델링 단계에서 비교할 수 있게 한다.
파고는 관측소가 실질적으로 2곳(중문해수욕장/제주해협)만 세그먼트에 매핑되고
제주남부는 항상 더 멀어 매핑되는 세그먼트가 0개인데(GIS 매핑 단계에서 이미
확인된 사실, 버그 아님) - IDW를 적용해도 3곳 중 사실상 2곳만 유의미하게
반영되므로 baseline(최근접 1개) 조인만 사용한다.
"""

import sys
import os
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.analysis.join_debris_ocean_data import DEBRIS_SITE_COORDS, nearest_station

SEGMENT_FEATURES_CSV = Path("data/processed/gis/jeju_coastline_features.csv")
STATIONS_CSV = Path("data/processed/gis/stations.csv")
WEATHER_CSV = Path("data/processed/weather_historical_merged.csv")
WAVE_CSV = Path("data/processed/wave_historical_merged.csv")
TIDE_CSV = Path("data/processed/tide_historical_merged.csv")
TARGET_CSV = Path("data/processed/debris_weather_joined.csv")
OUTPUT_CSV = Path("data/processed/gis/segment_ai_features.csv")

WEATHER_METRICS = [
    "avg_temp",
    "avg_wind_speed",
    "max_wind_speed",
    "max_wind_direction",
    "rainfall",
    "humidity",
    "sea_level_pressure",
]

IDW_POWER = 2
RISK_GRADE_LABELS = ["Low", "Medium", "High"]
EARTH_RADIUS_KM = 6371.0


def haversine_km_vec(lat1: np.ndarray, lon1: np.ndarray, lat2: float, lon2: float) -> np.ndarray:
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dphi = np.radians(lat2 - lat1)
    dlambda = np.radians(lon2 - lon1)
    a = np.sin(dphi / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(a))


def load_segment_features() -> pd.DataFrame:
    return pd.read_csv(SEGMENT_FEATURES_CSV, encoding="utf-8-sig")


def load_weather_stations() -> pd.DataFrame:
    stations = pd.read_csv(STATIONS_CSV, encoding="utf-8-sig")
    return stations[stations["station_type"] == "weather"].reset_index(drop=True)


def load_target() -> pd.DataFrame:
    target = pd.read_csv(TARGET_CSV, usecols=["zone", "date", "ea", "kg", "l"], parse_dates=["date"])
    dup = target.duplicated(subset=["zone", "date"]).sum()
    if dup:
        print(f"참고: 타겟 데이터에 zone+date가 중복인 레코드 {dup}건 있음 (그대로 유지)")
    return target


def assign_nearest_zone(seg_df: pd.DataFrame) -> pd.DataFrame:
    """세그먼트 centroid마다 가장 가까운 기존 쓰레기 모니터링 zone을 배정(최근접 좌표 방식)."""
    seg_df = seg_df.copy()
    nearest = seg_df.apply(
        lambda r: nearest_station((r["lat"], r["lon"]), DEBRIS_SITE_COORDS), axis=1
    )
    seg_df["matched_zone"] = nearest.apply(lambda t: t[0])
    seg_df["zone_dist_km"] = nearest.apply(lambda t: round(t[1], 2))
    return seg_df


def compute_weather_idw_weights(seg_df: pd.DataFrame, weather_stations: pd.DataFrame, power: int = IDW_POWER) -> pd.DataFrame:
    """세그먼트별 4개 기상관측소에 대한 정규화된 거리역가중치. index=segment_id, columns=관측소명."""
    weights = {}
    for _, st in weather_stations.iterrows():
        dist_km = haversine_km_vec(seg_df["lat"].values, seg_df["lon"].values, st["lat"], st["lon"])
        dist_m = np.maximum(dist_km * 1000.0, 1e-6)
        weights[st["station_name"]] = 1.0 / (dist_m ** power)

    weight_df = pd.DataFrame(weights, index=seg_df["segment_id"])
    weight_df = weight_df.div(weight_df.sum(axis=1), axis=0)
    return weight_df


def build_skeleton(seg_df: pd.DataFrame, target: pd.DataFrame) -> pd.DataFrame:
    skeleton = seg_df.merge(target, left_on="matched_zone", right_on="zone", how="inner")
    skeleton = skeleton.drop(columns=["zone"])
    return skeleton


def join_weather_baseline(skeleton: pd.DataFrame, weather_df: pd.DataFrame) -> pd.DataFrame:
    joined = skeleton.merge(
        weather_df,
        left_on=["nearest_weather_station", "date"],
        right_on=["station", "date"],
        how="left",
    )
    return joined.drop(columns=["station"])


def join_weather_idw(
    skeleton: pd.DataFrame, weather_df: pd.DataFrame, idw_weights: pd.DataFrame
) -> pd.DataFrame:
    result = skeleton.copy()
    station_names = idw_weights.columns.tolist()

    weight_wide = idw_weights.reset_index().rename(
        columns={name: f"w__{name}" for name in station_names}
    )
    result = result.merge(weight_wide, on="segment_id", how="left")

    for station_name in station_names:
        station_wx = weather_df[weather_df["station"] == station_name][["date"] + WEATHER_METRICS]
        station_wx = station_wx.rename(
            columns={m: f"{m}__{station_name}" for m in WEATHER_METRICS}
        )
        result = result.merge(station_wx, on="date", how="left")

    for metric in WEATHER_METRICS:
        val_cols = [f"{metric}__{s}" for s in station_names]
        w_cols = [f"w__{s}" for s in station_names]
        vals = result[val_cols].values
        weights = result[w_cols].values
        mask = ~np.isnan(vals)
        weighted_sum = np.where(mask, vals * weights, 0.0).sum(axis=1)
        weight_sum = np.where(mask, weights, 0.0).sum(axis=1)
        with np.errstate(invalid="ignore", divide="ignore"):
            idw = weighted_sum / weight_sum
        idw[weight_sum == 0] = np.nan
        result[f"{metric}_idw"] = idw

    drop_cols = [f"{m}__{s}" for m in WEATHER_METRICS for s in station_names]
    drop_cols += [f"w__{s}" for s in station_names]
    return result.drop(columns=drop_cols)


def load_wave_daily() -> pd.DataFrame:
    wave = pd.read_csv(
        WAVE_CSV,
        usecols=["datetime", "station", "wave_height_m", "max_wave_height_m"],
        parse_dates=["datetime"],
    )
    wave["date"] = wave["datetime"].dt.normalize()
    return wave.groupby(["station", "date"])[["wave_height_m", "max_wave_height_m"]].mean().reset_index()


def join_wave(skeleton: pd.DataFrame, wave_daily: pd.DataFrame) -> pd.DataFrame:
    joined = skeleton.merge(
        wave_daily,
        left_on=["nearest_wave_station", "date"],
        right_on=["station", "date"],
        how="left",
    )
    return joined.drop(columns=["station"])


def load_tide_daily() -> pd.DataFrame:
    print(f"  {TIDE_CSV} 로드 중 (약 1,000만 행, 시간이 다소 걸림)...")
    tide = pd.read_csv(
        TIDE_CSV,
        usecols=["datetime", "tide_cm"],
        parse_dates=["datetime"],
    )
    tide["date"] = tide["datetime"].dt.normalize()
    return tide.groupby("date")["tide_cm"].mean().reset_index()


def join_tide(skeleton: pd.DataFrame, tide_daily: pd.DataFrame) -> pd.DataFrame:
    """조위관측소가 1곳뿐이라 세그먼트/관측소 구분 없이 날짜만으로 join (전 세그먼트 공통값)."""
    return skeleton.merge(tide_daily, on="date", how="left")


def add_risk_targets(df: pd.DataFrame, target: pd.DataFrame) -> pd.DataFrame:
    """risk score/grade 기준은 세그먼트 단위로 부풀려진 df가 아니라 원본 target(169건)의
    kg 분포로 계산해야 zone별 배정 세그먼트 수 차이로 분포가 왜곡되지 않는다."""
    df = df.copy()
    kg_valid = target["kg"].dropna()

    kg_min, kg_max = kg_valid.min(), kg_valid.max()
    df["kg_risk_score"] = ((df["kg"] - kg_min) / (kg_max - kg_min)).clip(0, 1)

    _, edges = pd.qcut(kg_valid, q=len(RISK_GRADE_LABELS), retbins=True, duplicates="drop")
    edges = edges.copy()
    edges[0], edges[-1] = -np.inf, np.inf
    df["kg_risk_grade"] = pd.cut(df["kg"], bins=edges, labels=RISK_GRADE_LABELS, include_lowest=True)

    return df


def print_zone_mapping_summary(seg_df: pd.DataFrame) -> None:
    print("=== 세그먼트 -> zone 매핑 (최근접 좌표 방식) ===")
    print(seg_df["matched_zone"].value_counts())
    print("\nzone까지 거리(km) 분포:")
    print(seg_df["zone_dist_km"].describe()[["min", "mean", "max"]])


def print_missing_rates(df: pd.DataFrame, cols: List[str]) -> None:
    print("\n=== 최종 테이블 결측치 비율 ===")
    print((df[cols].isna().mean() * 100).round(1).to_string())


def print_idw_vs_baseline_correlation(df: pd.DataFrame) -> None:
    print("\n=== baseline vs IDW 상관관계 (거의 1이면 IDW 효과 미미) ===")
    for metric in WEATHER_METRICS:
        corr = df[[metric, f"{metric}_idw"]].corr().iloc[0, 1]
        print(f"  {metric}: r={corr:.3f}")


def assert_tide_is_segment_independent(df: pd.DataFrame) -> None:
    n_unique_per_date = df.groupby("date")["tide_cm"].nunique(dropna=True)
    assert (n_unique_per_date <= 1).all(), (
        "조위(tide_cm)는 세그먼트와 무관한 날짜 단위 feature여야 하는데 "
        "같은 날짜 안에서 값이 여러 개로 갈라짐"
    )
    print("\n검증 통과: 조위(tide_cm)는 날짜별로 세그먼트 전체가 동일한 값을 공유함")


def main() -> None:
    print("[1/7] 세그먼트-관측소 매핑 로드")
    seg_df = load_segment_features()

    print("[2/7] 세그먼트 -> zone 매핑")
    seg_df = assign_nearest_zone(seg_df)
    print_zone_mapping_summary(seg_df)

    print("\n[3/7] 타깃(쓰레기 수거량) 로드 및 skeleton 생성")
    target = load_target()
    skeleton = build_skeleton(seg_df, target)
    print(f"  세그먼트 {len(seg_df)}개 x zone별 실측 이벤트 -> skeleton {len(skeleton)}행")

    print("\n[4/7] 기상 join (baseline + IDW)")
    weather_stations = load_weather_stations()
    weather_df = pd.read_csv(WEATHER_CSV, parse_dates=["date"])
    idw_weights = compute_weather_idw_weights(seg_df, weather_stations)
    skeleton = join_weather_baseline(skeleton, weather_df)
    skeleton = join_weather_idw(skeleton, weather_df, idw_weights)

    print("[5/7] 파고 join (최근접 관측소, 일평균)")
    wave_daily = load_wave_daily()
    skeleton = join_wave(skeleton, wave_daily)

    print("[6/7] 조위 join (날짜 단위 공통 feature)")
    tide_daily = load_tide_daily()
    skeleton = join_tide(skeleton, tide_daily)
    assert_tide_is_segment_independent(skeleton)

    print("\n[7/7] risk score/grade 생성 및 검증")
    skeleton = add_risk_targets(skeleton, target)

    idw_cols = [f"{m}_idw" for m in WEATHER_METRICS]
    print_missing_rates(skeleton, WEATHER_METRICS + idw_cols + ["wave_height_m", "max_wave_height_m", "tide_cm", "kg"])
    print_idw_vs_baseline_correlation(skeleton)

    OUTPUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    skeleton.to_csv(OUTPUT_CSV, index=False, encoding="utf-8-sig")

    print(f"\n=== 완료: {len(skeleton)}행 x {skeleton.shape[1]}열 ===")
    print(f"→ {OUTPUT_CSV} 저장 완료")
    print("\nkg_risk_grade 분포:")
    print(skeleton["kg_risk_grade"].value_counts())


if __name__ == "__main__":
    main()
