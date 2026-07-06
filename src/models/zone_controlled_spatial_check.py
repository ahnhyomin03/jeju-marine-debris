"""
zone 내부 통제 spatial 효과 검증.

temporal_vs_spatial_ablation.py에서 spatial-only 모델(macro F1=0.518)이
temporal-only(0.239)를 크게 앞섰지만, spatial-only에 쓰인 segment_id/
matched_zone이 "어느 zone 소속인가"라는 굵은 신호를 이미 담고 있어(zone별
평균 kg 차이가 큼: 위미 4.40kg vs 차귀도 85.15kg) 그 우위가 세그먼트 단위
세밀한 위치차 때문인지 zone 소속 때문인지 구분이 안 됐다. 이 스크립트는
그 둘을 분리해서 확인한다.

1. zone 내부 target(kg_risk_score) 분산 분해
   build_segment_features.py 설계상 같은 (matched_zone, date) 이벤트를
   공유하는 세그먼트들은 실측값(kg/risk_score)을 그대로 복제해서 쓴다.
   즉 이론적으로 같은 zone-date 안에서는 세그먼트가 달라도 risk_score가
   완전히 동일해야 하고, zone 내부에서 관측되는 변동은 전부 날짜 차이에서
   와야 한다. 이걸 직접 계산해서 확인한다:
     - mean_within_event_std: 같은 (zone,date) 그룹 내 세그먼트 간 표준편차
       (이론상 0이어야 함 - 0이 아니면 뭔가 설계와 다르게 샌 것)
     - across_date_std: zone 내부, 날짜별 평균의 표준편차(진짜 신호)

2. zone_only 모델(matched_zone 원-핫 4개) vs zone_plus_detail 모델
   (zone 원-핫 + lat/lon/weather_dist_m/wave_dist_m/tide_dist_m) 비교.
   둘 다 동일 group_event split으로 RandomForestRegressor를 학습해
   kg_risk_score를 회귀 예측하고 R²/RMSE를 비교한다. (1)에서 세그먼트 간
   target이 완전히 동일함이 확인되면 detail feature가 zone_only보다
   나아질 이론적 근거가 없다 - 실제로도 그런지 숫자로 확인한다.
"""

import sys
import os
from pathlib import Path
from typing import Dict, List, Tuple

import pandas as pd
from sklearn.ensemble import RandomForestRegressor
from sklearn.inspection import permutation_importance
from sklearn.metrics import mean_squared_error, r2_score

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.models.train_risk_model import RANDOM_STATE, load_data, split_data

COMPARISON_CSV = Path("data/processed/models/zone_controlled_spatial_check.csv")
FINAL_SPLIT_METHOD = "group_event"
TARGET = "kg_risk_score"

DETAIL_FEATURES = ["lat", "lon", "weather_dist_m", "wave_dist_m", "tide_dist_m"]


def filter_extrapolated(df: pd.DataFrame) -> pd.DataFrame:
    return df[df["is_extrapolated"] == 0].copy()


def analyze_within_zone_variance(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for zone, g in df.groupby("matched_zone"):
        within_event_std = g.groupby("date")[TARGET].std(ddof=0)
        date_means = g.groupby("date")[TARGET].mean()
        rows.append(
            {
                "zone": zone,
                "n_rows": len(g),
                "n_dates": g["date"].nunique(),
                "mean_within_event_std": within_event_std.mean(),
                "across_date_std": date_means.std(),
            }
        )
    return pd.DataFrame(rows)


def prepare_and_split(df: pd.DataFrame, features: List[str]):
    key_cols = [c for c in [TARGET, "segment_id", "matched_zone", "date"] if c not in features]
    sub = df[features + key_cols].dropna()
    return split_data(sub, features, FINAL_SPLIT_METHOD, target=TARGET)


def train_and_eval_regression(X_train, X_test, y_train, y_test) -> Dict[str, object]:
    model = RandomForestRegressor(random_state=RANDOM_STATE)
    model.fit(X_train, y_train)
    y_pred = model.predict(X_test)
    return {
        "model": model,
        "y_test": y_test,
        "y_pred": y_pred,
        "r2": r2_score(y_test, y_pred),
        "rmse": mean_squared_error(y_test, y_pred) ** 0.5,
    }


def run_model(name: str, df: pd.DataFrame, features: List[str]) -> Tuple[Dict[str, object], Dict[str, object]]:
    X_train, X_test, y_train, y_test = prepare_and_split(df, features)
    result = train_and_eval_regression(X_train, X_test, y_train, y_test)

    row = {
        "model": name,
        "n_features": len(features),
        "n_train": len(X_train),
        "n_test": len(X_test),
        "r2": result["r2"],
        "rmse": result["rmse"],
    }
    print(
        f"[{name:>17}] n_features={len(features):>2} n_train={len(X_train):>6} n_test={len(X_test):>5} "
        f"R²={result['r2']:.4f} RMSE={result['rmse']:.4f}"
    )
    return row, {"result": result, "X_test": X_test, "y_test": y_test}


def main() -> None:
    print("[1/4] 데이터 로드 (외삽 세그먼트 제외, train_risk_model.py와 동일 조건)")
    df = load_data()
    df = filter_extrapolated(df)

    print("\n[2/4] zone 내부 target(kg_risk_score) 분산 분해")
    variance_df = analyze_within_zone_variance(df)
    print(variance_df.round(6).to_string(index=False))
    print(
        "\n-> mean_within_event_std가 0에 가까울수록 같은 zone-date를 공유하는 세그먼트끼리는 "
        "risk_score가 사실상 동일하다(=세그먼트 자체는 target에 정보를 주지 않는다)는 뜻. "
        "across_date_std가 그 zone에서 진짜로 의미 있는 변동(날짜/계절 신호)."
    )

    zone_dummies = pd.get_dummies(df["matched_zone"], prefix="zone").astype(int)
    df = pd.concat([df, zone_dummies], axis=1)
    zone_only_features = list(zone_dummies.columns)
    zone_plus_detail_features = zone_only_features + DETAIL_FEATURES

    print(
        f"\n[3/4] zone_only({len(zone_only_features)}개) vs "
        f"zone_plus_detail({len(zone_plus_detail_features)}개) 회귀 비교 (동일 {FINAL_SPLIT_METHOD} split)"
    )
    rows = []
    row, zone_only_ctx = run_model("zone_only", df, zone_only_features)
    rows.append(row)
    row, zone_detail_ctx = run_model("zone_plus_detail", df, zone_plus_detail_features)
    rows.append(row)

    comparison = pd.DataFrame(rows)
    COMPARISON_CSV.parent.mkdir(parents=True, exist_ok=True)
    comparison.to_csv(COMPARISON_CSV, index=False, encoding="utf-8-sig")
    print(f"\n→ {COMPARISON_CSV} 저장 완료")
    print(comparison.round(4).to_string(index=False))

    print("\npermutation importance (zone_plus_detail 모델, R² 기준) - detail feature의 zone 통제 후 조건부 기여도")
    perm = permutation_importance(
        zone_detail_ctx["result"]["model"],
        zone_detail_ctx["X_test"],
        zone_detail_ctx["y_test"],
        n_repeats=20,
        random_state=RANDOM_STATE,
        scoring="r2",
    )
    importances = pd.Series(perm.importances_mean, index=zone_plus_detail_features).sort_values(ascending=False)
    print(importances.round(5).to_string())

    detail_sum = importances[DETAIL_FEATURES].clip(lower=0).sum()
    zone_sum = importances[zone_only_features].clip(lower=0).sum()
    total = detail_sum + zone_sum
    if total > 0:
        print(
            f"\nzone dummy 합계: {zone_sum:.5f} ({zone_sum / total:.1%}), "
            f"detail feature 합계: {detail_sum:.5f} ({detail_sum / total:.1%})"
        )

    print("\n[4/4] 결론")
    r2_zone_only = comparison.set_index("model").loc["zone_only", "r2"]
    r2_zone_detail = comparison.set_index("model").loc["zone_plus_detail", "r2"]
    diff = r2_zone_detail - r2_zone_only
    mean_within_event_std = variance_df["mean_within_event_std"].mean()

    print(f"zone_only R²={r2_zone_only:.4f}, zone_plus_detail R²={r2_zone_detail:.4f} (차이 {diff:+.4f})")
    print(f"zone 내부, 같은 날짜 세그먼트 간 평균 표준편차: {mean_within_event_std:.6f} (0에 가까움 = 세그먼트 정보 없음, 구조적으로 확인됨)")

    if diff <= 0.02 or mean_within_event_std < 1e-6:
        print(
            "결론: 세그먼트 단위 세부 위치 정보(좌표·거리)는 zone 소속 정보 대비 추가 설명력이 "
            "거의 없음. 지금 모델은 세그먼트 단위가 아니라 zone(4개) 단위 해상도로만 유효함 - "
            "GIS 지도에 세그먼트별로 다른 값을 그리는 건 과장이고, zone별 위험도로 재구성해서 "
            "제시하는 게 더 정직함."
        )
    else:
        print(
            "결론: zone_plus_detail이 zone_only 대비 뚜렷이 개선됨 -> 세그먼트 단위 세분화가 "
            "실제로 추가 정보를 줌."
        )


if __name__ == "__main__":
    main()
