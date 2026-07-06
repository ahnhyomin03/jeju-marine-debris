"""
쓰레기+파고+조위+기상 통합 데이터(join_debris_weather_data.py 결과물,
data/processed/debris_weather_joined.csv)에 대한 탐색적 데이터 분석(EDA).

목적: 단순 시각화가 아니라 "어떤 변수가 해양쓰레기 발생량(kg)을 설명하는가"를
확인해서 이후 AI 모델(src/models/train_baseline_model.py)에 넣을 feature를
추천하는 것. 결과 그래프는 docs/images/에, 요약 리포트는
docs/eda_results.md에 저장.
"""

import sys
import os
from pathlib import Path
from typing import Dict, List, Tuple

import pandas as pd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

matplotlib.rcParams["font.family"] = "AppleGothic"
matplotlib.rcParams["axes.unicode_minus"] = False

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

INPUT_CSV = Path("data/processed/debris_weather_joined.csv")
IMG_DIR = Path("docs/images")
REPORT_PATH = Path("docs/eda_results.md")

TARGET_COLS = ["kg", "ea", "l"]
FEATURE_COLS = [
    "wave_height_m",
    "max_wave_height_m",
    "tide_cm",
    "avg_temp",
    "avg_wind_speed",
    "max_wind_speed",
    "rainfall",
    "humidity",
    "sea_level_pressure",
]

# 기상청 풍향은 22.5도 간격(16방위)으로 관측되므로 그대로 각 방위에 대응
COMPASS_16 = [
    "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
    "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
]

CORR_THRESHOLD = 0.1
MISSING_THRESHOLD = 40.0


def load_data() -> pd.DataFrame:
    return pd.read_csv(INPUT_CSV, parse_dates=["date"])


def print_basic_info(df: pd.DataFrame) -> None:
    print("=== 1. 데이터 기본 정보 ===")
    print(f"데이터 개수: {len(df)}행, {df.shape[1]}열")
    print("\n컬럼 및 타입:")
    print(df.dtypes)
    print("\n결측치 개수:")
    print(df.isna().sum())
    print("\n기초통계량:")
    print(df.describe())


def analyze_target_distributions(df: pd.DataFrame, targets: List[str]) -> pd.DataFrame:
    print("\n=== 2. 타깃 변수 분포 (kg / ea / l) ===")
    stats_rows = []
    fig, axes = plt.subplots(2, len(targets), figsize=(5 * len(targets), 8))
    for i, col in enumerate(targets):
        vals = df[col].dropna()
        skew, kurt = vals.skew(), vals.kurt()
        stats_rows.append(
            {"target": col, "n": len(vals), "mean": vals.mean(), "median": vals.median(),
             "std": vals.std(), "skew": skew, "kurtosis": kurt}
        )

        axes[0][i].hist(vals, bins=20, color="steelblue", alpha=0.8)
        axes[0][i].set_title(f"{col} 히스토그램 (n={len(vals)})")
        axes[1][i].boxplot(vals)
        axes[1][i].set_title(f"{col} 박스플롯")

        print(f"  {col}: n={len(vals)}, mean={vals.mean():.2f}, median={vals.median():.2f}, "
              f"skew={skew:.3f}, kurtosis={kurt:.3f}")

    plt.tight_layout()
    plt.savefig(IMG_DIR / "target_distribution.png", dpi=120)
    plt.close(fig)

    return pd.DataFrame(stats_rows)


def analyze_feature_distributions(df: pd.DataFrame, features: List[str]) -> None:
    print("\n=== 3. Feature 분포 ===")
    ncols = 3
    nrows = -(-len(features) // ncols)
    fig, axes = plt.subplots(nrows, ncols, figsize=(5 * ncols, 4 * nrows))
    axes = axes.flatten()

    for ax, col in zip(axes, features):
        vals = df[col].dropna()
        ax.hist(vals, bins=20, color="seagreen", alpha=0.8)
        ax.set_title(f"{col} (n={len(vals)})")
        print(f"  {col}: n={len(vals)}, mean={vals.mean():.2f}, std={vals.std():.2f}")

    for ax in axes[len(features):]:
        ax.axis("off")

    plt.tight_layout()
    plt.savefig(IMG_DIR / "feature_histograms.png", dpi=120)
    plt.close(fig)


def compute_correlation_matrix(df: pd.DataFrame, feature_cols: List[str], target_cols: List[str]) -> pd.DataFrame:
    cols = target_cols + feature_cols
    return df[cols].corr(method="pearson")


def get_target_feature_correlation(corr_matrix: pd.DataFrame, feature_cols: List[str], target: str) -> pd.Series:
    return corr_matrix.loc[feature_cols, target].sort_values(key=lambda s: s.abs(), ascending=False)


def analyze_correlations(
    df: pd.DataFrame, feature_cols: List[str], target_cols: List[str], target: str = "kg"
) -> Tuple[pd.DataFrame, pd.Series]:
    print("\n=== 4. 상관관계 분석 ===")
    corr_matrix = compute_correlation_matrix(df, feature_cols, target_cols)
    target_corr = get_target_feature_correlation(corr_matrix, feature_cols, target)

    print(f"{target}과(와) 각 feature의 상관계수 (절댓값 내림차순):")
    print(target_corr.to_string())

    cols = corr_matrix.columns.tolist()
    fig, ax = plt.subplots(figsize=(10, 8))
    im = ax.imshow(corr_matrix.values, cmap="coolwarm", vmin=-1, vmax=1)
    ax.set_xticks(range(len(cols)))
    ax.set_xticklabels(cols, rotation=45, ha="right")
    ax.set_yticks(range(len(cols)))
    ax.set_yticklabels(cols)
    for i in range(len(cols)):
        for j in range(len(cols)):
            ax.text(j, i, f"{corr_matrix.values[i, j]:.2f}", ha="center", va="center", fontsize=7)
    fig.colorbar(im, ax=ax, label="Pearson r")
    ax.set_title("변수 간 상관관계 (Pearson)")
    plt.tight_layout()
    plt.savefig(IMG_DIR / "correlation_heatmap.png", dpi=120)
    plt.close(fig)

    return corr_matrix, target_corr


def analyze_by_zone(df: pd.DataFrame) -> pd.DataFrame:
    print("\n=== 5. 지역(zone) 분석 ===")
    zone_stats = df.groupby("zone")[["kg", "ea", "l"]].mean()
    print(zone_stats)

    labels = {"kg": "평균 무게(kg)", "ea": "평균 개수(ea)", "l": "평균 부피(l)"}
    fig, axes = plt.subplots(1, 3, figsize=(15, 4))
    for ax, col in zip(axes, ["kg", "ea", "l"]):
        ax.bar(zone_stats.index, zone_stats[col], color="steelblue")
        ax.set_title(labels[col])
        ax.tick_params(axis="x", rotation=30)
    plt.tight_layout()
    plt.savefig(IMG_DIR / "zone_average.png", dpi=120)
    plt.close(fig)

    return zone_stats


def analyze_seasonality(df: pd.DataFrame) -> pd.DataFrame:
    print("\n=== 6. 계절성 분석 ===")
    df = df.copy()
    df["month"] = df["date"].dt.month
    monthly = df.groupby("month")[["kg", "avg_wind_speed", "wave_height_m"]].mean()
    print(monthly)

    specs = [
        ("kg", "평균 쓰레기 무게(kg)"),
        ("avg_wind_speed", "평균 풍속(m/s)"),
        ("wave_height_m", "평균 유의파고(m)"),
    ]
    fig, axes = plt.subplots(3, 1, figsize=(8, 10), sharex=True)
    for ax, (col, label) in zip(axes, specs):
        ax.plot(monthly.index, monthly[col], marker="o")
        ax.set_ylabel(label)
    axes[-1].set_xlabel("월")
    axes[0].set_title("월별 추세")
    plt.tight_layout()
    plt.savefig(IMG_DIR / "monthly_trend.png", dpi=120)
    plt.close(fig)

    return monthly


def _degree_to_compass16(deg: float) -> object:
    if pd.isna(deg):
        return pd.NA
    idx = int(round(deg / 22.5)) % 16
    return COMPASS_16[idx]


def analyze_wind_direction(df: pd.DataFrame) -> pd.Series:
    print("\n=== 7. 풍향 분석 ===")
    wind_dir_16 = df["max_wind_direction"].apply(_degree_to_compass16)
    stats = df.assign(wind_dir_16=wind_dir_16).groupby("wind_dir_16")["kg"].mean()
    stats = stats.reindex([d for d in COMPASS_16 if d in stats.index])
    print(stats)

    fig, ax = plt.subplots(figsize=(10, 5))
    ax.bar(stats.index, stats.values, color="steelblue")
    ax.set_ylabel("평균 쓰레기 무게(kg)")
    ax.set_title("풍향별(16방위) 평균 쓰레기량")
    plt.tight_layout()
    plt.savefig(IMG_DIR / "wind_direction_analysis.png", dpi=120)
    plt.close(fig)

    return stats


def analyze_missing_rates(df: pd.DataFrame, cols: List[str]) -> pd.Series:
    print("\n=== 8. 결측치 분석 ===")
    missing_pct = (df[cols].isna().mean() * 100).sort_values(ascending=False)
    print(missing_pct.to_string())
    return missing_pct


def recommend_features(
    target_corr: pd.Series,
    missing_rates: pd.Series,
    corr_threshold: float = CORR_THRESHOLD,
    missing_threshold: float = MISSING_THRESHOLD,
) -> Tuple[List[str], List[str], Dict[str, str]]:
    print("\n=== 9. AI 입력 변수 추천 ===")
    recommended, excluded, reasons = [], [], {}

    for feature in target_corr.index:
        r = target_corr[feature]
        miss = missing_rates.get(feature, 0.0)
        if miss > missing_threshold:
            excluded.append(feature)
            reasons[feature] = f"결측률 {miss:.1f}%로 높아 사용 시 표본 손실이 큼 (kg와 r={r:.3f})"
        elif abs(r) < corr_threshold:
            excluded.append(feature)
            reasons[feature] = f"kg와 상관계수가 약함 (r={r:.3f})"
        else:
            recommended.append(feature)
            reasons[feature] = f"kg와 상관계수 r={r:.3f}, 결측률 {miss:.1f}%로 사용 가능"

    print("추천:")
    for f in recommended:
        print(f"  + {f}: {reasons[f]}")
    print("제외 추천:")
    for f in excluded:
        print(f"  - {f}: {reasons[f]}")

    return recommended, excluded, reasons


def generate_report(
    df: pd.DataFrame,
    target_stats: pd.DataFrame,
    target_corr: pd.Series,
    zone_stats: pd.DataFrame,
    monthly: pd.DataFrame,
    missing_rates: pd.Series,
    recommended: List[str],
    excluded: List[str],
    reasons: Dict[str, str],
) -> None:
    n = len(df)
    top_corr = target_corr.head(5)
    peak_month = monthly["kg"].idxmax()
    top_zone = zone_stats["kg"].idxmax()

    lines = [
        "# EDA 결과 요약 (쓰레기+파고+조위+기상 통합 데이터)",
        "",
        f"- 대상 데이터: `{INPUT_CSV}` ({n}건, {df['date'].min().date()} ~ {df['date'].max().date()})",
        "",
        "## 주요 상관관계 (kg 기준, 절댓값 상위 5개)",
        "",
        "| feature | r |",
        "|---|---|",
    ]
    lines += [f"| {feat} | {r:.3f} |" for feat, r in top_corr.items()]

    lines += [
        "",
        "## 지역별 특징",
        "",
        "| zone | 평균 kg | 평균 ea | 평균 l |",
        "|---|---|---|---|",
    ]
    lines += [
        f"| {zone} | {row['kg']:.2f} | {row['ea']:.2f} | {row['l']:.2f} |"
        for zone, row in zone_stats.iterrows()
    ]
    lines.append(f"\n쓰레기 발생량(kg 기준)이 가장 높은 지점은 **{top_zone}**임.")

    lines += [
        "",
        "## 계절성",
        "",
        f"월별 평균 kg가 가장 높은 달은 **{peak_month}월**임 (풍속·파고와 함께 `docs/images/monthly_trend.png` 참고).",
        "",
        "## 결측치 요약",
        "",
        "| 변수 | 결측률(%) |",
        "|---|---|",
    ]
    lines += [f"| {col} | {pct:.1f} |" for col, pct in missing_rates.items()]

    lines += [
        "",
        "## 추천 Feature",
        "",
        "### 추천",
        "",
    ]
    lines += [f"- `{f}`: {reasons[f]}" for f in recommended] or ["- (없음)"]
    lines += [
        "",
        "### 제외 추천",
        "",
    ]
    lines += [f"- `{f}`: {reasons[f]}" for f in excluded] or ["- (없음)"]

    lines += [
        "",
        "## 향후 AI 모델 설계 방향",
        "",
        f"- 표본 수가 {n}건으로 적고, 일부 feature(특히 rainfall)는 결측률이 높아 "
        "과적합에 취약함. 추천 feature 위주로 변수 수를 최소화한 baseline 모델부터 "
        "시작하는 것이 안전함.",
        "- `docs/decisions.md`에 기록된 대로 파고/조위/관광객 데이터 단독으로는 "
        "유의미한 관계를 찾지 못한 전례가 있으므로, feature importance 결과를 "
        "성급히 인과관계로 해석하지 않도록 주의.",
        "- baseline은 `src/models/train_baseline_model.py`(Random Forest)이며, "
        "이후 XGBoost/LightGBM과 성능을 비교할 기준선으로 사용.",
        "",
    ]

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n→ {REPORT_PATH} 저장 완료")


def main() -> None:
    IMG_DIR.mkdir(parents=True, exist_ok=True)

    df = load_data()
    print_basic_info(df)

    target_stats = analyze_target_distributions(df, TARGET_COLS)
    analyze_feature_distributions(df, FEATURE_COLS)
    _, target_corr = analyze_correlations(df, FEATURE_COLS, TARGET_COLS, target="kg")
    zone_stats = analyze_by_zone(df)
    monthly = analyze_seasonality(df)
    analyze_wind_direction(df)
    missing_rates = analyze_missing_rates(df, FEATURE_COLS + TARGET_COLS)
    recommended, excluded, reasons = recommend_features(target_corr, missing_rates)

    generate_report(df, target_stats, target_corr, zone_stats, monthly, missing_rates, recommended, excluded, reasons)


if __name__ == "__main__":
    main()
