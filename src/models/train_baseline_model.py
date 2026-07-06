"""
쓰레기+파고+조위+기상 통합 데이터(data/processed/debris_weather_joined.csv)로
Random Forest 회귀 baseline 모델을 학습.

Feature는 하드코딩하지 않고 eda_debris_weather.py의 추천 로직(상관계수·결측률
기준)을 그대로 재사용해서 선정. 이 모델은 이후 XGBoost, LightGBM과 비교할
baseline으로 사용.
"""

import sys
import os
from pathlib import Path
from typing import Dict, List, Tuple

import pandas as pd
import matplotlib
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import train_test_split

matplotlib.use("Agg")
import matplotlib.pyplot as plt

matplotlib.rcParams["font.family"] = "AppleGothic"
matplotlib.rcParams["axes.unicode_minus"] = False

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.analysis.eda_debris_weather import (
    FEATURE_COLS,
    TARGET_COLS,
    analyze_missing_rates,
    compute_correlation_matrix,
    get_target_feature_correlation,
    load_data,
    recommend_features,
)

TARGET_COL = "kg"
IMG_DIR = Path("docs/images")
TEST_SIZE = 0.2
RANDOM_STATE = 42


def select_features(df: pd.DataFrame) -> List[str]:
    corr_matrix = compute_correlation_matrix(df, FEATURE_COLS, TARGET_COLS)
    target_corr = get_target_feature_correlation(corr_matrix, FEATURE_COLS, TARGET_COL)
    missing_rates = analyze_missing_rates(df, FEATURE_COLS)
    recommended, _, _ = recommend_features(target_corr, missing_rates)

    if not recommended:
        print("경고: 추천 기준을 만족하는 feature가 없어 상관계수 절댓값 상위 3개로 대체합니다.")
        recommended = list(target_corr.abs().sort_values(ascending=False).index[:3])

    return recommended


def load_training_data(df: pd.DataFrame, features: List[str], target: str) -> Tuple[pd.DataFrame, pd.Series]:
    sub = df[features + [target]].dropna()
    print(f"\n결측치 제거 후 학습 가능 표본 수: {len(sub)}건 (원본 {len(df)}건)")
    return sub[features], sub[target]


def train_and_evaluate(X: pd.DataFrame, y: pd.Series) -> Tuple[RandomForestRegressor, Dict[str, float]]:
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=TEST_SIZE, random_state=RANDOM_STATE
    )

    model = RandomForestRegressor(random_state=RANDOM_STATE)
    model.fit(X_train, y_train)
    y_pred = model.predict(X_test)

    metrics = {
        "r2": r2_score(y_test, y_pred),
        "rmse": mean_squared_error(y_test, y_pred) ** 0.5,
        "mae": mean_absolute_error(y_test, y_pred),
        "n_train": len(X_train),
        "n_test": len(X_test),
    }
    return model, metrics


def plot_feature_importance(model: RandomForestRegressor, features: List[str]) -> pd.Series:
    importances = pd.Series(model.feature_importances_, index=features).sort_values(ascending=False)

    fig, ax = plt.subplots(figsize=(8, 5))
    ax.barh(importances.index[::-1], importances.values[::-1], color="steelblue")
    ax.set_xlabel("Feature Importance")
    ax.set_title(f"Random Forest Baseline - Feature Importance (target: {TARGET_COL})")
    plt.tight_layout()

    IMG_DIR.mkdir(parents=True, exist_ok=True)
    plt.savefig(IMG_DIR / "feature_importance.png", dpi=120)
    plt.close(fig)

    return importances


def main() -> None:
    df = load_data()

    print("=== Baseline Feature 선정 (EDA 추천 기준 재사용) ===")
    features = select_features(df)
    print(f"\n선정된 feature: {features}")

    X, y = load_training_data(df, features, TARGET_COL)
    model, metrics = train_and_evaluate(X, y)

    print(f"\n=== Baseline 모델 성능 (target={TARGET_COL}) ===")
    print(f"학습 표본: {metrics['n_train']}건, 테스트 표본: {metrics['n_test']}건")
    print(f"R²   = {metrics['r2']:.3f}")
    print(f"RMSE = {metrics['rmse']:.3f}")
    print(f"MAE  = {metrics['mae']:.3f}")

    importances = plot_feature_importance(model, features)
    print("\nFeature Importance:")
    print(importances.to_string())
    print(f"\n→ {IMG_DIR / 'feature_importance.png'} 저장 완료")


if __name__ == "__main__":
    main()
