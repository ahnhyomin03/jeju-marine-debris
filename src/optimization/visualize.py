"""
folium 기반 최적화 경로 시각화. zone별 색상 구분(프로젝트 전체에서 일관되게
쓰는 팔레트 - src/models/build_zone_risk_summary.py의 ZONE_COLORS와 동일).
"""

import sys
import os
from pathlib import Path

import folium
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

# dataviz 스킬 팔레트(categorical, 고정 순서) - build_zone_risk_summary.py와 동일하게 맞춤
ZONE_COLORS = {
    "제주 김녕리": "#2a78d6",  # blue
    "제주 사계리": "#1baf7a",  # aqua
    "제주 차귀도": "#eb6834",  # orange
    "제주 위미": "#4a3aa7",   # violet
}
DROPPED_COLOR = "#898781"  # muted gray - 보류(다음 라운드) 세그먼트


def plot_routes_folium(
    result: dict,
    nodes: pd.DataFrame,
    output_path: str = "docs/images/optimized_routes.html",
    confidence_note: str = None,
) -> str:
    center_lat = nodes["lat"].mean()
    center_lon = nodes["lon"].mean()
    m = folium.Map(location=[center_lat, center_lon], zoom_start=10, tiles="CartoDB positron")

    node_lookup = nodes.set_index(nodes.index)

    # depot 마커
    for _, row in nodes[nodes["is_depot"]].iterrows():
        color = ZONE_COLORS.get(row["zone"], "#000000")
        folium.Marker(
            location=[row["lat"], row["lon"]],
            popup=f"집하장(잠정 좌표): {row['zone']}",
            icon=folium.Icon(color="black", icon="home", prefix="fa"),
        ).add_to(m)
        folium.CircleMarker(
            location=[row["lat"], row["lon"]],
            radius=10,
            color=color,
            fill=True,
            fill_opacity=0.9,
            weight=3,
        ).add_to(m)

    # 차량별 경로
    for route in result["routes"]:
        if not route["vehicle_used"]:
            continue
        zone = route["depot_zone"]
        color = ZONE_COLORS.get(zone, "#000000")
        coords = [
            (node_lookup.loc[idx, "lat"], node_lookup.loc[idx, "lon"]) for idx in route["node_sequence"]
        ]
        folium.PolyLine(
            coords,
            color=color,
            weight=3,
            opacity=0.8,
            tooltip=f"차량 {route['vehicle_id']} ({zone}) - {route['num_segments']}개 세그먼트, "
            f"{route['distance_km']}km, {route['time_min']}분, {route['cost_won']:,}원",
        ).add_to(m)

        for order, idx in enumerate(route["node_sequence"]):
            r = node_lookup.loc[idx]
            if r["is_depot"]:
                continue
            folium.CircleMarker(
                location=[r["lat"], r["lon"]],
                radius=4,
                color=color,
                fill=True,
                fill_opacity=0.85,
                popup=f"{r['node_id']} (방문순서 {order}) risk_score={r['risk_score']:.2f}",
            ).add_to(m)

    # 보류(드롭)된 세그먼트
    dropped_ids = set(result.get("dropped_segment_ids", []))
    if dropped_ids:
        dropped_rows = nodes[nodes["node_id"].isin(dropped_ids)]
        for _, r in dropped_rows.iterrows():
            folium.CircleMarker(
                location=[r["lat"], r["lon"]],
                radius=3,
                color=DROPPED_COLOR,
                fill=True,
                fill_opacity=0.5,
                popup=f"{r['node_id']} - 이번 라운드 보류(다음 라운드로 이월) risk_score={r['risk_score']:.2f}",
            ).add_to(m)

    _add_legend(m, dropped_ids_present=bool(dropped_ids), confidence_note=confidence_note)

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    m.save(output_path)
    print(f"→ {output_path} 저장 완료")
    return output_path


def _add_legend(m: folium.Map, dropped_ids_present: bool, confidence_note: str = None) -> None:
    rows = "".join(
        f'<div style="display:flex;align-items:center;gap:6px;margin:2px 0;">'
        f'<span style="width:12px;height:12px;background:{color};border-radius:3px;display:inline-block;"></span>'
        f'<span style="font-size:12.5px;">{zone}</span></div>'
        for zone, color in ZONE_COLORS.items()
    )
    if dropped_ids_present:
        rows += (
            f'<div style="display:flex;align-items:center;gap:6px;margin:2px 0;">'
            f'<span style="width:12px;height:12px;background:{DROPPED_COLOR};border-radius:3px;display:inline-block;"></span>'
            f'<span style="font-size:12.5px;">보류(다음 라운드)</span></div>'
        )
    note_html = (
        f'<div style="margin-top:8px;padding-top:6px;border-top:1px solid #e5e3df;'
        f'font-size:11px;color:#7a463e;max-width:220px;line-height:1.4;">{confidence_note}</div>'
        if confidence_note
        else ""
    )
    legend_html = f"""
    <div style="position: fixed; bottom: 30px; left: 30px; z-index: 9999;
                background: white; padding: 10px 12px; border-radius: 8px;
                box-shadow: 0 1px 4px rgba(0,0,0,0.3); font-family: sans-serif;">
      <div style="font-size:11px;font-weight:700;letter-spacing:.05em;color:#52514e;
                  text-transform:uppercase;margin-bottom:6px;">ZONE</div>
      {rows}
      {note_html}
    </div>
    """
    m.get_root().html.add_child(folium.Element(legend_html))


if __name__ == "__main__":
    from src.optimization.data_loader import load_segments_or_dummy, filter_priority_zones, add_estimated_demand
    from src.optimization.route_optimizer import build_nodes, solve_vrp

    segments = load_segments_or_dummy()
    top = filter_priority_zones(segments)
    top = add_estimated_demand(top)
    nodes = build_nodes(top)
    result = solve_vrp(nodes, time_limit_sec=15)
    plot_routes_folium(result, nodes)
