"""
build_coastline_segments.py

목적:
  국립해양조사원 전국 해안선 Shapefile(2026_해안선.shp)에서 제주 지역만 추출한 뒤,
  일정 길이(기본 500m)의 Segment로 분할하고 각 Segment의 중심점(Centroid)을 생성한다.

입력:
  data/raw/coastline/2026_해안선.shp (+ .dbf .shx .prj .cpg)

출력:
  data/processed/gis/jeju_coastline_segments.geojson   (분할된 Segment, LineString)
  data/processed/gis/jeju_coastline_centroids.geojson  (Segment 중심점, Point)
  data/processed/gis/jeju_coastline_centroids.csv       (AI Feature 생성용 CSV)

사용법:
  python build_coastline_segments.py --segment-length 500
  python build_coastline_segments.py --segment-length 1000
"""

import argparse
import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import Point
from shapely.ops import linemerge, substring

# 제주 지역 GRP_SGG 코드 (해안선_속성테이블_명세서 기준)
JEJU_SGG_CODES = [50110, 50130]  # 50110: 제주시, 50130: 서귀포시

# 통계 미반영(다리/강하구) 및 미분류 해안선 제외 여부
EXCLUDE_NON_STATISTICAL = True  # GRP_STA == 'N' 제외


def load_jeju_coastline(shp_path: str) -> gpd.GeoDataFrame:
    gdf = gpd.read_file(shp_path)
    jeju = gdf[gdf["GRP_SGG"].isin(JEJU_SGG_CODES)].copy()

    if EXCLUDE_NON_STATISTICAL:
        jeju = jeju[jeju["GRP_STA"] == "Y"]

    if jeju.crs is None:
        raise ValueError("입력 Shapefile에 CRS(.prj) 정보가 없습니다.")

    return jeju


def merge_lines_by_admin(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """
    제주시/서귀포시 별로 개별 해안선 LineString들을 최대한 하나로 연결한다.
    (linemerge는 서로 끝점이 맞닿아 연속되는 라인들만 하나로 합침.
     섬 단위로 여러 개의 폐곡선/분리된 라인이 생기는 것은 정상이다.)
    """
    records = []
    for sgg_name, sub in gdf.groupby("SGG_NAM"):
        merged = linemerge(sub.geometry.tolist())
        # linemerge 결과는 LineString 또는 MultiLineString
        if merged.geom_type == "LineString":
            lines = [merged]
        else:
            lines = list(merged.geoms)

        for i, line in enumerate(lines):
            records.append(
                {
                    "sgg_name": sgg_name,
                    "line_idx": i,
                    "length_m": line.length,
                    "geometry": line,
                }
            )

    return gpd.GeoDataFrame(records, crs=gdf.crs)


def cut_into_segments(merged_gdf: gpd.GeoDataFrame, segment_length: float) -> gpd.GeoDataFrame:
    """각 병합 라인을 segment_length(m) 단위로 절단한다. 마지막 조각은 짧게 남을 수 있음."""
    segments = []
    seg_counter = 0

    for _, row in merged_gdf.iterrows():
        line = row.geometry
        total_len = line.length
        n_full = int(total_len // segment_length)

        cut_points = [i * segment_length for i in range(n_full + 1)]
        if cut_points[-1] < total_len:
            cut_points.append(total_len)

        for start, end in zip(cut_points[:-1], cut_points[1:]):
            seg = substring(line, start, end)
            if seg.is_empty or seg.length == 0:
                continue
            seg_counter += 1
            segments.append(
                {
                    "segment_id": f"SEG_{seg_counter:05d}",
                    "sgg_name": row["sgg_name"],
                    "source_line_idx": row["line_idx"],
                    "length_m": seg.length,
                    "geometry": seg,
                }
            )

    return gpd.GeoDataFrame(segments, crs=merged_gdf.crs)


def make_centroids(segments_gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """각 Segment의 중간 지점(라인 길이 기준 50% 지점)을 대표 좌표로 사용한다.
    (geometry.centroid는 굴곡이 심한 해안선에서 실제 라인을 벗어날 수 있어 substring 중점을 사용)
    """
    centroid_rows = []
    for _, row in segments_gdf.iterrows():
        line = row.geometry
        mid_point: Point = line.interpolate(0.5, normalized=True)
        centroid_rows.append(
            {
                "segment_id": row["segment_id"],
                "sgg_name": row["sgg_name"],
                "length_m": row["length_m"],
                "geometry": mid_point,
            }
        )
    return gpd.GeoDataFrame(centroid_rows, crs=segments_gdf.crs)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--shp-path",
        default="data/raw/coastline/2026_해안선.shp",
        help="원본 전국 해안선 Shapefile 경로",
    )
    parser.add_argument(
        "--segment-length",
        type=float,
        default=500,
        help="Segment 길이(미터). 기본 500m",
    )
    parser.add_argument(
        "--out-dir",
        default="data/processed/gis",
        help="출력 디렉토리",
    )
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"[1/5] 제주 해안선 로드: {args.shp_path}")
    jeju = load_jeju_coastline(args.shp_path)
    print(f"   -> {len(jeju)}개 라인 (제주시/서귀포시, 통계반영분)")
    print(f"   -> 원본 CRS: {jeju.crs}")

    print("[2/5] 라인 병합 (linemerge)")
    merged = merge_lines_by_admin(jeju)
    print(f"   -> 병합 후 {len(merged)}개 연속 라인")

    print(f"[3/5] {args.segment_length}m 단위 Segment 분할")
    segments = cut_into_segments(merged, args.segment_length)
    print(f"   -> 총 {len(segments)}개 Segment 생성")
    print(f"   -> 총 길이: {segments['length_m'].sum() / 1000:.1f} km")

    print("[4/5] Segment 중심점(Centroid) 생성")
    centroids = make_centroids(segments)

    print("[5/5] WGS84(EPSG:4326)로 변환 후 저장")
    segments_wgs = segments.to_crs(epsg=4326)
    centroids_wgs = centroids.to_crs(epsg=4326)

    seg_path = out_dir / "jeju_coastline_segments.geojson"
    cen_path = out_dir / "jeju_coastline_centroids.geojson"
    csv_path = out_dir / "jeju_coastline_centroids.csv"

    segments_wgs.to_file(seg_path, driver="GeoJSON")
    centroids_wgs.to_file(cen_path, driver="GeoJSON")

    csv_df = pd.DataFrame(
        {
            "segment_id": centroids_wgs["segment_id"],
            "sgg_name": centroids_wgs["sgg_name"],
            "length_m": centroids_wgs["length_m"],
            "lon": centroids_wgs.geometry.x,
            "lat": centroids_wgs.geometry.y,
        }
    )
    csv_df.to_csv(csv_path, index=False, encoding="utf-8-sig")

    print(f"\n완료:")
    print(f"  - {seg_path}")
    print(f"  - {cen_path}")
    print(f"  - {csv_path}")


if __name__ == "__main__":
    main()
