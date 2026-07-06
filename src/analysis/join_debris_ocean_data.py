"""
국가 해안쓰레기 모니터링 169건(제주 4개 지점) + 파고 실측(load_historical_wave.py) +
조위 실측(load_historical_tide.py)을 지리적 최근접 관측소 기준, ±3일 윈도우
평균으로 결합.

⚠️ 쓰레기 지점 좌표는 국가 해안쓰레기 모니터링 API 응답에 없음(zone 이름만
제공). 아래 DEBRIS_SITE_COORDS는 MEIS(해양환경정보포털) 지도상 실제 마커
위치 확인 + Google Places 지오코딩으로 확보한 좌표(2026-07-05 갱신)이며,
이전에 쓰던 위키백과/OSM 기반 근사치보다 정확도가 높음. 자세한 비교는
docs/historical_join_results.md 참고.
"""

import sys
import os
import math
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.fetch.fetch_coastal_debris import fetch_coastal_debris

# 쓰레기 모니터링 지점 좌표 (출처: MEIS 해양환경정보포털 지도 마커 확인 +
# Google Places 지오코딩, 2026-07-05 갱신 — 이전 위키백과/OSM 근사치를 대체)
# 차귀도: 모니터링 지점은 차귀도 섬 자체가 아니라 맞은편 마을인 자구내포구 기준
DEBRIS_SITE_COORDS = {
    "제주 김녕리": (33.5588, 126.7543),
    "제주 사계리": (33.2231, 126.2975),
    "제주 차귀도": (33.3092, 126.1654),
    "제주 위미": (33.2747, 126.6598),
}

# 이전(위키백과/OSM 근사) 좌표 — 거리 비교용으로만 보관
DEBRIS_SITE_COORDS_OLD = {
    "제주 김녕리": (33.55654, 126.76030),
    "제주 사계리": (33.23000, 126.31100),
    "제주 차귀도": (33.31528, 126.16139),
    "제주 위미": (33.28495, 126.65378),
}

# 파고 관측소 좌표 (원본 txt 파일 헤더 기준, 최신 연도값)
# ⚠️ 제주해협은 2019→2020년 사이 좌표가 바뀜: 2016~2019년 (33.911805, 126.492111),
# 2020년 이후 (33.700111, 126.5905). 아래 값은 2020년 이후 기준이라
# 2019년 이전 매칭 거리는 실제로 더 멀었음 (문서 참고).
WAVE_STATION_COORDS = {
    "제주남부": (32.090416, 126.965861),
    "제주해협": (33.700111, 126.590500),
    "중문해수욕장": (33.234500, 126.409555),
}

TIDE_STATION_COORDS = {
    "제주조위관측소": (33.527475, 126.543169),
}

WAVE_HISTORICAL_CSV = "data/processed/wave_historical_merged.csv"
TIDE_HISTORICAL_CSV = "data/processed/tide_historical_merged.csv"
OUTPUT_CSV = "data/processed/debris_ocean_joined.csv"

WINDOW_DAYS = 3


def haversine_km(lat1, lon1, lat2, lon2):
    R = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


def nearest_station(site_coord, station_coords: dict):
    """station_coords: {station_name: (lat, lon)}. 가장 가까운 (관측소명, 거리km) 반환."""
    best_name, best_dist = None, float("inf")
    for name, (lat, lon) in station_coords.items():
        d = haversine_km(site_coord[0], site_coord[1], lat, lon)
        if d < best_dist:
            best_name, best_dist = name, d
    return best_name, best_dist


def build_site_station_map():
    """쓰레기 지점 → (최근접 파고관측소, 거리km, 최근접 조위관측소, 거리km)"""
    mapping = {}
    for site, coord in DEBRIS_SITE_COORDS.items():
        wave_name, wave_dist = nearest_station(coord, WAVE_STATION_COORDS)
        tide_name, tide_dist = nearest_station(coord, TIDE_STATION_COORDS)
        mapping[site] = {
            "wave_station": wave_name,
            "wave_dist_km": round(wave_dist, 1),
            "tide_station": tide_name,
            "tide_dist_km": round(tide_dist, 1),
        }
    return mapping


def windowed_mean(indexed_df: pd.DataFrame, target_date: pd.Timestamp, col: str, days=WINDOW_DAYS):
    """indexed_df: datetime 인덱스로 정렬된 DataFrame. ±days일 윈도우 평균과 유효개수 반환."""
    lo = target_date - pd.Timedelta(days=days)
    hi = target_date + pd.Timedelta(days=days) + pd.Timedelta(hours=23, minutes=59)
    window = indexed_df.loc[lo:hi, col]
    valid = window.dropna()
    if len(valid) == 0:
        return None, 0
    return valid.mean(), len(valid)


def load_debris_records() -> pd.DataFrame:
    records = fetch_coastal_debris(zone_name="제주", num_of_rows=300)
    df = pd.DataFrame(records)
    df["date"] = pd.to_datetime(df["date"])
    for col in ("ea", "kg", "l"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def print_coord_distance_comparison():
    """이전(위키백과/OSM) 좌표 대비 신규(MEIS+Google Places) 좌표의 관측소 거리 비교."""
    print("=== 좌표 갱신 전/후 관측소 거리 비교 (km) ===")
    rows = []
    for site in DEBRIS_SITE_COORDS:
        old_coord = DEBRIS_SITE_COORDS_OLD[site]
        new_coord = DEBRIS_SITE_COORDS[site]
        old_wave_name, old_wave_dist = nearest_station(old_coord, WAVE_STATION_COORDS)
        new_wave_name, new_wave_dist = nearest_station(new_coord, WAVE_STATION_COORDS)
        old_tide_name, old_tide_dist = nearest_station(old_coord, TIDE_STATION_COORDS)
        new_tide_name, new_tide_dist = nearest_station(new_coord, TIDE_STATION_COORDS)
        rows.append({
            "지점": site,
            "파고_이전관측소": old_wave_name, "파고_이전거리": round(old_wave_dist, 1),
            "파고_신규관측소": new_wave_name, "파고_신규거리": round(new_wave_dist, 1),
            "조위_이전거리": round(old_tide_dist, 1),
            "조위_신규거리": round(new_tide_dist, 1),
        })
    comp_df = pd.DataFrame(rows)
    print(comp_df.to_string(index=False))
    return comp_df


def join_all():
    site_map = build_site_station_map()

    print("=== 지점 → 최근접 관측소 매핑 ===")
    for site, m in site_map.items():
        print(f"  {site}: 파고={m['wave_station']}({m['wave_dist_km']}km), "
              f"조위={m['tide_station']}({m['tide_dist_km']}km)")

    debris = load_debris_records()
    print(f"\n국가 해안쓰레기 모니터링 레코드: {len(debris)}건")

    wave_df = pd.read_csv(
        WAVE_HISTORICAL_CSV,
        usecols=["datetime", "station", "wave_height_m", "max_wave_height_m"],
        parse_dates=["datetime"],
    )
    tide_df = pd.read_csv(
        TIDE_HISTORICAL_CSV,
        usecols=["datetime", "tide_cm"],
        parse_dates=["datetime"],
    )
    tide_indexed = tide_df.set_index("datetime").sort_index()

    wave_indexed_by_station = {
        name: g.set_index("datetime").sort_index()
        for name, g in wave_df.groupby("station")
    }

    rows = []
    for _, rec in debris.iterrows():
        site = rec["zone"]
        m = site_map[site]
        wave_station_df = wave_indexed_by_station[m["wave_station"]]

        wave_h_mean, wave_n = windowed_mean(wave_station_df, rec["date"], "wave_height_m")
        max_wave_h_mean, _ = windowed_mean(wave_station_df, rec["date"], "max_wave_height_m")
        tide_mean, tide_n = windowed_mean(tide_indexed, rec["date"], "tide_cm")

        rows.append({
            "zone": site,
            "date": rec["date"],
            "ea": rec["ea"],
            "kg": rec["kg"],
            "l": rec["l"],
            "wave_station": m["wave_station"],
            "wave_dist_km": m["wave_dist_km"],
            "wave_height_m": wave_h_mean,
            "max_wave_height_m": max_wave_h_mean,
            "wave_match_n": wave_n,
            "tide_station": m["tide_station"],
            "tide_dist_km": m["tide_dist_km"],
            "tide_cm": tide_mean,
            "tide_match_n": tide_n,
        })

    result = pd.DataFrame(rows)
    return result


if __name__ == "__main__":
    comp_df = print_coord_distance_comparison()
    comp_df.to_csv("data/processed/coord_update_comparison.csv", index=False, encoding="utf-8-sig")
    print()

    result = join_all()
    result.to_csv(OUTPUT_CSV, index=False, encoding="utf-8-sig")

    total = len(result)
    wave_ok = result["wave_height_m"].notna().sum()
    tide_ok = result["tide_cm"].notna().sum()
    both_ok = (result["wave_height_m"].notna() & result["tide_cm"].notna()).sum()

    print(f"\n=== 조인 성공률 (±{WINDOW_DAYS}일 윈도우, 총 {total}건) ===")
    print(f"파고 매칭 성공: {wave_ok}건 ({wave_ok/total:.1%})")
    print(f"조위 매칭 성공: {tide_ok}건 ({tide_ok/total:.1%})")
    print(f"파고+조위 둘 다 성공: {both_ok}건 ({both_ok/total:.1%})")
    print(f"\n→ {OUTPUT_CSV} 저장 완료")

    print("\n지점별 조인 성공률:")
    print(result.groupby("zone").apply(
        lambda g: pd.Series({
            "건수": len(g),
            "파고매칭": g["wave_height_m"].notna().sum(),
            "조위매칭": g["tide_cm"].notna().sum(),
        }),
        include_groups=False,
    ))
