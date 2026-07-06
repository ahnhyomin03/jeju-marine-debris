"""
temporal-only vs spatial-only vs full 모델 ablation 실험.

data/processed/gis/segment_ai_features.csv와 이미 채택된 최종 모델 설정
(train_risk_model.py: group_event split, 강수량 제외, 외삽 제외)을 그대로
재사용해서, feature를 시간 축(tide_cm + 월/계절 dummy)만 쓰는 모델과 공간 축
(segment_id/zone/sgg_name/lat·lon/nearest_*_station/*_dist_m)만 쓰는 모델을
각각 학습하고, 기존 full 모델(=train_risk_model.py의 최종 채택 feature 12개)과
비교한다.

목적: "지금 모델이 실제로 공간적 차별화를 하고 있는가, 아니면 계절성만
맞히고 있는가"를 확인하는 것.

세 모델 모두 동일하게 group_event split + 외삽(20km 초과) 세그먼트 제외를
적용해 표본 필터링 조건은 통일하고 feature 선택만 다르게 한다. 다만 dropna로
걸러지는 실제 표본 수는 feature별 결측 패턴에 따라 달라진다(예: full 모델은
파고 27.5%/기상 16% 결측이 섞여 있어 temporal/spatial-only보다 표본이 적음) -
결과 CSV의 n_train/n_test를 함께 봐야 공정한 비교가 됨.

spatial-only에 쓰는 segment_id/zone/sgg_name/nearest_*_station은 문자열이라
pd.factorize로 정수 코드화(단순 label encoding)해서 넣는다 - 트리 모델이라
순서 자체엔 의미를 안 두지만, 원-핫 대신 쓴 실용적 선택이라는 점은 참고.
nearest_tide_station은 관측소가 1곳뿐이라 상수 컬럼이 되므로 importance가
항상 0에 가깝게 나오는 게 정상.
"""

import sys
import os
from pathlib import Path
from typing import Dict, List, Tuple

import pandas as pd
from sklearn.inspection import permutation_importance

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.models.train_risk_model import RANDOM_STATE, load_data, split_data, train_and_eval

COMPARISON_CSV = Path("data/processed/models/temporal_vs_spatial_ablation.csv")
FINAL_SPLIT_METHOD = "group_event"

CATEGORICAL_COLS = [
    "segment_id",
    "matched_zone",
    "sgg_name",
    "nearest_weather_station",
    "nearest_wave_station",
    "nearest_tide_station",
]
SPATIAL_BASE = ["lat", "lon", "weather_dist_m", "wave_dist_m", "tide_dist_m"]
TEMPORAL_BASE = ["tide_cm"]

# train_risk_model.py 최종 채택 feature 목록(강수량 제외, 외삽 flag 제외)과 동일
FULL_FEATURES = [
    "avg_temp",
    "avg_wind_speed",
    "max_wind_speed",
    "max_wind_direction",
    "humidity",
    "sea_level_pressure",
    "wave_height_m",
    "max_wave_height_m",
    "tide_cm",
    "weather_dist_m",
    "wave_dist_m",
    "tide_dist_m",
]

# full 모델 permutation importance 그룹 분류
# temporal: 날짜에 따라 값이 바뀌는 실측 환경 변수 / spatial: 세그먼트별로 고정된 거리
FULL_TEMPORAL_GROUP = [
    "avg_temp",
    "avg_wind_speed",
    "max_wind_speed",
    "max_wind_direction",
    "humidity",
    "sea_level_pressure",
    "wave_height_m",
    "max_wave_height_m",
    "tide_cm",
]
FULL_SPATIAL_GROUP = ["weather_dist_m", "wave_dist_m", "tide_dist_m"]

SEASON_MAP = {
    12: "winter", 1: "winter", 2: "winter",
    3: "spring", 4: "spring", 5: "spring",
    6: "summer", 7: "summer", 8: "summer",
    9: "fall", 10: "fall", 11: "fall",
}


def filter_extrapolated(df: pd.DataFrame) -> pd.DataFrame:
    return df[df["is_extrapolated"] == 0].copy()


def add_temporal_features(df: pd.DataFrame) -> Tuple[pd.DataFrame, List[str]]:
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"])
    df["month"] = df["date"].dt.month
    season = df["month"].map(SEASON_MAP)
    dummies = pd.get_dummies(season, prefix="season").astype(int)
    df = pd.concat([df, dummies], axis=1)
    return df, list(dummies.columns)


def add_spatial_codes(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for col in CATEGORICAL_COLS:
        df[f"{col}_code"] = pd.factorize(df[col])[0]
    return df


def prepare_and_split(df: pd.DataFrame, features: List[str]):
    key_cols = [c for c in ["kg_risk_grade", "segment_id", "matched_zone", "date"] if c not in features]
    sub = df[features + key_cols].dropna()
    return split_data(sub, features, FINAL_SPLIT_METHOD)


def run_model(name: str, df: pd.DataFrame, features: List[str]) -> Tuple[Dict[str, object], Dict[str, object]]:
    X_train, X_test, y_train, y_test = prepare_and_split(df, features)
    result = train_and_eval(X_train, X_test, y_train, y_test)

    row = {
        "model": name,
        "n_features": len(features),
        "n_train": len(X_train),
        "n_test": len(X_test),
        "accuracy": result["accuracy"],
        "macro_f1": result["macro_f1"],
    }
    print(
        f"[{name:>13}] n_features={len(features):>2} n_train={len(X_train):>6} n_test={len(X_test):>5} "
        f"acc={result['accuracy']:.3f} macro_f1={result['macro_f1']:.3f}"
    )
    return row, {"result": result, "X_test": X_test, "y_test": y_test}


def summarize_permutation_importance(
    result: Dict[str, object], X_test: pd.DataFrame, y_test: pd.Series
) -> Tuple[pd.Series, float, float]:
    perm = permutation_importance(
        result["model"], X_test, y_test, n_repeats=20, random_state=RANDOM_STATE, scoring="f1_macro"
    )
    importances = pd.Series(perm.importances_mean, index=X_test.columns).clip(lower=0)
    temporal_sum = importances[FULL_TEMPORAL_GROUP].sum()
    spatial_sum = importances[FULL_SPATIAL_GROUP].sum()
    return importances, temporal_sum, spatial_sum


def main() -> None:
    print("[1/4] 데이터 로드 및 feature 준비 (train_risk_model.load_data/split_data/train_and_eval 재사용)")
    df = load_data()
    df = filter_extrapolated(df)
    df, season_cols = add_temporal_features(df)
    df = add_spatial_codes(df)

    temporal_features = TEMPORAL_BASE + ["month"] + season_cols
    spatial_features = SPATIAL_BASE + [f"{c}_code" for c in CATEGORICAL_COLS]

    print(f"  temporal-only ({len(temporal_features)}개): {temporal_features}")
    print(f"  spatial-only  ({len(spatial_features)}개): {spatial_features}")
    print(f"  full          ({len(FULL_FEATURES)}개): {FULL_FEATURES}")

    print(f"\n[2/4] 세 모델 학습/평가 (동일 {FINAL_SPLIT_METHOD} split, 외삽 세그먼트 공통 제외)")
    rows = []
    row, temporal_ctx = run_model("temporal_only", df, temporal_features)
    rows.append(row)
    row, spatial_ctx = run_model("spatial_only", df, spatial_features)
    rows.append(row)
    row, full_ctx = run_model("full", df, FULL_FEATURES)
    rows.append(row)

    comparison = pd.DataFrame(rows)
    COMPARISON_CSV.parent.mkdir(parents=True, exist_ok=True)
    comparison.to_csv(COMPARISON_CSV, index=False, encoding="utf-8-sig")
    print(f"\n→ {COMPARISON_CSV} 저장 완료")
    print(comparison.round(3).to_string(index=False))

    print("\n[3/4] full 모델 permutation importance (macro F1 기준, n_repeats=20)")
    importances, temporal_sum, spatial_sum = summarize_permutation_importance(
        full_ctx["result"], full_ctx["X_test"], full_ctx["y_test"]
    )
    print(importances.sort_values(ascending=False).round(4).to_string())
    total = temporal_sum + spatial_sum
    print(f"\ntemporal 그룹({len(FULL_TEMPORAL_GROUP)}개) 합계: {temporal_sum:.4f} ({temporal_sum / total:.1%})")
    print(f"spatial 그룹({len(FULL_SPATIAL_GROUP)}개) 합계: {spatial_sum:.4f} ({spatial_sum / total:.1%})")

    print("\n[4/4] 결론")
    idx = comparison.set_index("model")["macro_f1"]
    temporal_f1, spatial_f1, full_f1 = idx["temporal_only"], idx["spatial_only"], idx["full"]
    ratio = spatial_f1 / temporal_f1 if temporal_f1 else float("nan")

    print(f"temporal_only macro_f1={temporal_f1:.3f}, spatial_only macro_f1={spatial_f1:.3f}, full macro_f1={full_f1:.3f}")
    print(f"spatial_only / temporal_only 비율: {ratio:.2f}")
    print(f"permutation importance 기준 temporal:spatial 비중 = {temporal_sum / total:.1%} : {spatial_sum / total:.1%}")

    if spatial_f1 < temporal_f1 - 0.02:
        print(
            "결론: spatial-only 성능이 temporal-only 대비 확연히 낮음 "
            "-> 지금 모델은 사실상 계절성 예측기에 가까움"
        )
    else:
        print(
            "결론: spatial-only 성능이 temporal-only에 준함 "
            "-> 공간 차별화가 실제로 존재함"
        )


if __name__ == "__main__":
    main()
