"""
세그먼트 데이터 로드 - VRP 모델의 입력.

실제 데이터: data/processed/gis/segment_with_zone_risk.csv
  (src/models/build_zone_risk_summary.py 산출물, 1,304개 세그먼트)
  컬럼: segment_id, lat, lon, zone, zone_risk_score, zone_risk_grade

이 파일이 없는 환경(예: 다른 컴�터에서 파이프라인을 처음부터 안 돌린 경우)을
대비해 동일 스키마의 더미 데이터 생성 함수도 제공한다 - end-to-end 동작
확인용.
"""

import sys
import os
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.optimization.config import CONFIG  # noqa: E402

SEGMENT_CSV = Path("data/processed/gis/segment_with_zone_risk.csv")

# 더미 데이터 생성 시 기준으로 쓸 zone 중심 좌표(실제 depot 잠정 좌표와 동일 - config.py 참고)
DUMMY_ZONE_CENTERS = {
    "제주 김녕리": (33.5588, 126.7543),
    "제주 사계리": (33.2231, 126.2975),
    "제주 차귀도": (33.3092, 126.1654),
    "제주 위미": (33.2747, 126.6598),
}
DUMMY_ZONE_RISK_SCORE = {
    "제주 차귀도": 1.0,
    "제주 김녕리": 0.435,
    "제주 사계리": 0.119,
    "제주 위미": 0.0,
}


def load_segments(path: Path = SEGMENT_CSV) -> pd.DataFrame:
    """실제 세그먼트 데이터 로드. columns: segment_id, zone, lat, lon, risk_score, risk_grade."""
    df = pd.read_csv(path)
    df = df.rename(columns={"zone_risk_score": "risk_score", "zone_risk_grade": "risk_grade"})
    return df[["segment_id", "zone", "lat", "lon", "risk_score", "risk_grade"]]


def generate_dummy_segments(n_per_zone: int = 20, seed: int = 42) -> pd.DataFrame:
    """실제 파일이 없을 때 end-to-end 테스트용 더미 세그먼트 생성.
    zone 중심 좌표 주변에 ~500m~1.5km 간격으로 흩뿌린 좌표를 사용해
    실제 해안선 세그먼트 분포를 대략 흉내낸다."""
    rng = np.random.default_rng(seed)
    rows = []
    seg_num = 1
    for zone, (lat0, lon0) in DUMMY_ZONE_CENTERS.items():
        base_score = DUMMY_ZONE_RISK_SCORE[zone]
        for _ in range(n_per_zone):
            # 위경도 1도 ≈ 111km이므로 0.01도 ≈ 1.1km 반경 내 산포
            lat = lat0 + rng.uniform(-0.01, 0.01)
            lon = lon0 + rng.uniform(-0.01, 0.01)
            # zone 대표 risk_score에 약간의 잡음을 줘서 세그먼트별 차이를 흉내(실측 아님)
            score = float(np.clip(base_score + rng.normal(0, 0.03), 0, 1))
            grade = "High" if score >= 0.66 else "Medium" if score >= 0.33 else "Low"
            rows.append(
                {
                    "segment_id": f"DUMMY_{seg_num:05d}",
                    "zone": zone,
                    "lat": lat,
                    "lon": lon,
                    "risk_score": round(score, 3),
                    "risk_grade": grade,
                }
            )
            seg_num += 1
    return pd.DataFrame(rows)


def load_segments_or_dummy(path: Path = SEGMENT_CSV) -> pd.DataFrame:
    """실제 파일이 있으면 로드, 없으면 더미 데이터로 대체(경고 출력)."""
    if path.exists():
        return load_segments(path)
    print(f"⚠️  {path}가 없어 더미 데이터로 대체합니다 (end-to-end 테스트 목적, 실제 결과 아님)")
    return generate_dummy_segments()


def filter_priority_zones(df: pd.DataFrame, priority_zone_count: int = None) -> pd.DataFrame:
    """위험도 상위 N개 zone(전체 4개 zone 중)을 이번 라운드 수거 대상으로 필터링.

    ⚠️ 세그먼트 단위 percentile 필터가 아니라 zone 단위 개수 필터인 이유:
    risk_score는 세그먼트가 아니라 zone 단위로 동일한 값이 부여돼 있다
    (zone_controlled_spatial_check.csv로 세그먼트 단위 차등에 근거가 없음이
    확인됨 - docs/chagwido_wave_gap_investigation.md 등 참고). 즉 risk_score
    고유값이 zone당 1개, 전체 4개뿐이라 "세그먼트 상위 X%" 같은 percentile
    필터는 zone 경계에서만 끊길 수 있어(예: 30%를 요청해도 실제로는 zone 하나가
    통째로 더 들어가 66%가 선택되는 식) 애초에 이 데이터 해상도에 맞는
    개념이 아니다. 그래서 처음부터 "risk_score 기준 상위 N개 zone을 통째로
    선택"이라는, 데이터가 실제로 가진 zone 해상도에 맞는 필터로 설계했다 -
    이건 zone 경계에서 필터링 결과가 어긋나는 걸 사후 보정한 게 아니라,
    애초에 percentile 개념 자체를 데이터 해상도에 맞게 다시 정의한 것이다.

    priority_zone_count=2가 기본값인 이유: 4개 zone(김녕리·사계리·차귀도·위미)
    중 risk_score 상위 2개(현재 데이터 기준 차귀도=High, 김녕리=Medium)를
    선택하면 전체 세그먼트의 약 66%가 대상이 된다 - 세그먼트 단위 "상위 30%"를
    시도했을 때 실제로 나왔던 바로 그 결과와 동일하다(우연이 아니라 애초에
    zone 경계 때문에 그렇게 나왔던 것을 그대로 정식 필터 기준으로 채택함)."""
    if priority_zone_count is None:
        priority_zone_count = CONFIG["priority_zone_count"]

    zone_scores = df.groupby("zone")["risk_score"].first().sort_values(ascending=False)
    selected_zones = zone_scores.index[:priority_zone_count].tolist()
    selected = df[df["zone"].isin(selected_zones)].copy()

    actual_fraction = len(selected) / len(df)
    print(
        f"우선순위 필터링: zone 단위로 처리 - risk_score는 세그먼트가 아니라 zone당 "
        f"동일값이라 세그먼트 percentile 필터는 zone 해상도와 안 맞음 -> 애초에 "
        f"'위험도 상위 {priority_zone_count}개 zone(전체 {len(zone_scores)}개 중)' 필터로 설계함.\n"
        f"  선택된 zone: {selected_zones} -> {len(selected)}/{len(df)}개 세그먼트 "
        f"(전체의 {actual_fraction:.0%})"
    )
    print(selected["zone"].value_counts().to_string())
    return selected


def add_estimated_demand(df: pd.DataFrame) -> pd.DataFrame:
    """세그먼트별 예상 수거량(kg) 근사 - risk_score에 선형 비례(config.py 근거 주석 참고).
    실측 세그먼트별 수거량 데이터가 오면 이 함수만 교체하면 됨."""
    df = df.copy()
    base = CONFIG["segment_base_demand_kg"]
    scale = CONFIG["segment_risk_demand_scale_kg"]
    df["demand_kg"] = (base + df["risk_score"] * scale).round(1)
    return df


if __name__ == "__main__":
    segments = load_segments_or_dummy()
    print(f"\n로드된 세그먼트: {len(segments)}개")
    print(segments["zone"].value_counts())

    top = filter_priority_zones(segments)
    top = add_estimated_demand(top)
    print(f"\n예상 수거량(demand_kg) 요약:\n{top['demand_kg'].describe()}")
