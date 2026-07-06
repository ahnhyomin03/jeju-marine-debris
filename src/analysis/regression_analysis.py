"""
제주 해안쓰레기 발생량(169건) + 월별 제주 입도객 통계 결합 후 회귀분석.

배경: 파고·조위만 사용한 이전 분석(join_debris_ocean_data.py,
regression_debris_ocean.py)에서는 "예측모델 구축은 아직 어렵다"는 결론이
났음. 이번엔 관광객 유입량 변수를 추가해서, 관광객 유입량과 쓰레기
발생량 사이에 통계적으로 유의미한 연관이 있는지를 (표본 크기의 한계를
인지한 채) 신중하게 검증하는 것이 목적 — 새 예측모델을 만드는 게 목적이
아님.

입력:
  data/raw/jeju_marine_debris_FINAL.csv       (169건)
  data/raw/jeju_visitor_monthly_2003_2026.csv (2003.01~2026.04 월별)

출력:
  data/processed/debris_visitor_joined.csv
  docs/images/visitor_eda_*.png
  docs/images/visitor_regression_*.png
  (콘솔에 회귀분석 summary, VIF, 통계적 정직성 체크 출력)
"""

import os
import pandas as pd
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import statsmodels.api as sm
from statsmodels.stats.outliers_influence import variance_inflation_factor

matplotlib.rcParams["font.family"] = "AppleGothic"
matplotlib.rcParams["axes.unicode_minus"] = False

DEBRIS_CSV = "data/raw/jeju_marine_debris_FINAL.csv"
VISITOR_CSV = "data/raw/jeju_visitor_monthly_2003_2026.csv"
JOINED_CSV = "data/processed/debris_visitor_joined.csv"
IMG_DIR = "docs/images"

os.makedirs(IMG_DIR, exist_ok=True)


# ---------- 1단계: 데이터 조인 ----------

def load_and_join():
    debris = pd.read_csv(DEBRIS_CSV)
    debris["date"] = pd.to_datetime(debris["date"])
    debris["yyyymm"] = debris["date"].dt.year * 100 + debris["date"].dt.month

    visitor = pd.read_csv(VISITOR_CSV)

    merged = debris.merge(
        visitor, left_on="yyyymm", right_on="date", how="left", suffixes=("", "_visitor")
    )

    total = len(merged)
    matched = merged["total"].notna().sum()
    print(f"=== 1단계: 조인 결과 ===")
    print(f"쓰레기 레코드 {total}건 중 관광객 데이터 매칭: {matched}건 ({matched/total:.1%})")
    if matched < total:
        unmatched = merged[merged["total"].isna()][["zonename", "date", "yyyymm"]]
        print("매칭 실패 레코드:")
        print(unmatched)
    return merged


# ---------- 2단계: 파생변수 ----------

def add_derived_vars(merged: pd.DataFrame) -> pd.DataFrame:
    # 연도별 월평균 입도객수 (해당 연도 1~12월 전체 평균, visitor 원본 기준)
    visitor = pd.read_csv(VISITOR_CSV)
    year_avg = visitor.groupby("year")["total"].mean().rename("year_avg_visitors")

    merged = merged.merge(year_avg, left_on="year", right_index=True, how="left")
    merged["total_visitors_that_month"] = merged["total"]
    merged["visitor_seasonal_index"] = merged["total"] / merged["year_avg_visitors"]
    merged["visitor_yoy"] = merged["total_yoy_pct"]

    print("\n=== 2단계: 파생변수 요약 ===")
    print(merged[["total_visitors_that_month", "visitor_seasonal_index", "visitor_yoy"]].describe())
    return merged


# ---------- 3단계: EDA ----------

def run_eda(df: pd.DataFrame):
    print("\n=== 3단계: EDA ===")

    # 3-1. 종속변수 분포 히스토그램
    fig, axes = plt.subplots(1, 3, figsize=(15, 4))
    for ax, col, label in zip(axes, ("ea", "kg", "l"), ("개수(ea)", "무게(kg)", "부피(l)")):
        vals = df[col].dropna()
        ax.hist(vals, bins=20, color="steelblue", alpha=0.8)
        ax.set_title(f"{label} 분포 (n={len(vals)})")
        ax.set_xlabel(label)
    plt.tight_layout()
    plt.savefig(f"{IMG_DIR}/visitor_eda_histograms.png", dpi=120)
    plt.close(fig)

    for col in ("ea", "kg", "l"):
        vals = df[col].dropna()
        print(f"  {col}: n={len(vals)}, mean={vals.mean():.1f}, median={vals.median():.1f}, "
              f"skew={vals.skew():.2f}, max={vals.max():.1f}")

    # 3-2. 독립변수 vs 종속변수 산점도 (지점별 색상 구분)
    x_vars = [("visitor_seasonal_index", "관광객 계절지수"), ("visitor_yoy", "관광객 전년동월비(%)")]
    y_vars = [("ea", "개수(ea)"), ("kg", "무게(kg)"), ("l", "부피(l)")]

    fig, axes = plt.subplots(2, 3, figsize=(15, 8))
    for i, (xcol, xlabel) in enumerate(x_vars):
        for j, (ycol, ylabel) in enumerate(y_vars):
            ax = axes[i][j]
            sub = df[[xcol, ycol, "zonename"]].dropna()
            for zone, g in sub.groupby("zonename"):
                ax.scatter(g[xcol], g[ycol], label=zone, alpha=0.7, s=25)
            ax.set_xlabel(xlabel)
            ax.set_ylabel(ylabel)
            n = len(sub)
            if n >= 2:
                corr = sub[xcol].corr(sub[ycol])
                ax.set_title(f"n={n}, r={corr:.2f}")
            else:
                ax.set_title(f"n={n}")
            if i == 0 and j == 0:
                ax.legend(fontsize=7)
    plt.tight_layout()
    plt.savefig(f"{IMG_DIR}/visitor_eda_scatter.png", dpi=120)
    plt.close(fig)

    # 3-3. 지점별 boxplot
    fig, axes = plt.subplots(1, 3, figsize=(15, 4))
    for ax, col, label in zip(axes, ("ea", "kg", "l"), ("개수(ea)", "무게(kg)", "부피(l)")):
        sub = df[["zonename", col]].dropna()
        zones = sorted(sub["zonename"].unique())
        data = [sub[sub["zonename"] == z][col].values for z in zones]
        ax.boxplot(data, tick_labels=zones)
        ax.set_title(label)
        ax.tick_params(axis="x", rotation=30)
    plt.tight_layout()
    plt.savefig(f"{IMG_DIR}/visitor_eda_boxplot_by_zone.png", dpi=120)
    plt.close(fig)

    zone_stats = df.groupby("zonename")[["ea", "kg", "l"]].agg(["count", "mean", "std"])
    print("\n지점별 분포 (지점 고정효과 필요성 판단용):")
    print(zone_stats)

    # 3-4. 연도별 추세
    fig, axes = plt.subplots(1, 3, figsize=(15, 4))
    year_means = df.groupby("year")[["ea", "kg", "l"]].mean()
    for ax, col, label in zip(axes, ("ea", "kg", "l"), ("개수(ea)", "무게(kg)", "부피(l)")):
        ax.plot(year_means.index, year_means[col], marker="o")
        ax.set_title(f"{label} 연도별 평균")
        ax.set_xlabel("연도")
    plt.tight_layout()
    plt.savefig(f"{IMG_DIR}/visitor_eda_year_trend.png", dpi=120)
    plt.close(fig)

    print("\n연도별 평균 추세 (연도가 혼란변수일 가능성 확인용):")
    print(year_means)


# ---------- 4단계: 회귀분석 ----------

MIN_SAMPLE = 30


def compute_vif(X_no_const: pd.DataFrame):
    """variance_inflation_factor는 상수항이 없으면 값이 왜곡되므로(원점을 지나는
    회귀로 계산됨) 상수항을 넣은 행렬로 계산한 뒤 상수항 행은 제외하고 반환."""
    X = sm.add_constant(X_no_const)
    vif_data = pd.DataFrame()
    vif_data["variable"] = X.columns
    vif_data["VIF"] = [variance_inflation_factor(X.values, i) for i in range(X.shape[1])]
    return vif_data[vif_data["variable"] != "const"].reset_index(drop=True)


def run_regression(df: pd.DataFrame, target: str):
    print(f"\n{'='*60}\n=== 회귀분석: target={target} ===\n{'='*60}")

    base_cols = ["visitor_seasonal_index", "visitor_yoy", "year", target, "zonename"]
    sub = df[base_cols].dropna().copy()
    n = len(sub)
    print(f"표본 수(n) = {n}")
    if n < MIN_SAMPLE:
        print(f"  표본 {MIN_SAMPLE}건 미만 - 회귀분석 스킵")
        return None

    # 지점별 표본 수 (통계적 정직성 체크용)
    print("지점별 표본 수:")
    print(sub["zonename"].value_counts())

    y = sub[target]

    # 모델 A: 지점 고정효과 없음
    X_a = sm.add_constant(sub[["visitor_seasonal_index", "visitor_yoy", "year"]])
    model_a = sm.OLS(y, X_a).fit()
    print("\n--- 모델 A (지점 고정효과 없음) ---")
    print(model_a.summary())

    # VIF (지점 고정효과 없는 모델의 수치형 독립변수 기준)
    print("\nVIF (다중공선성 체크, const 제외):")
    vif = compute_vif(sub[["visitor_seasonal_index", "visitor_yoy", "year"]])
    print(vif.to_string(index=False))

    # 모델 B: 지점 고정효과 포함 (zonename 더미, 기준범주 자동 drop)
    zone_dummies = pd.get_dummies(sub["zonename"], prefix="zone", drop_first=True, dtype=float)
    X_b = sm.add_constant(pd.concat(
        [sub[["visitor_seasonal_index", "visitor_yoy", "year"]], zone_dummies], axis=1
    ))
    model_b = sm.OLS(y, X_b).fit()
    print("\n--- 모델 B (지점 고정효과 포함) ---")
    print(model_b.summary())

    # 변수개수 대비 표본크기 체크
    n_vars_a = X_a.shape[1] - 1
    n_vars_b = X_b.shape[1] - 1
    print(f"\n표본/변수 비율: 모델A n={n}/변수{n_vars_a}개 = {n/n_vars_a:.1f}, "
          f"모델B n={n}/변수{n_vars_b}개 = {n/n_vars_b:.1f}")
    if n / n_vars_b < 10:
        print("  ⚠️ 표본/변수 비율이 10 미만 - 과적합 위험이 있음 (일반적 권장 기준 미달)")

    return {"model_a": model_a, "model_b": model_b, "n": n, "vif": vif}


if __name__ == "__main__":
    merged = load_and_join()
    merged = add_derived_vars(merged)
    merged.to_csv(JOINED_CSV, index=False, encoding="utf-8-sig")
    print(f"\n→ {JOINED_CSV} 저장 완료")

    run_eda(merged)

    results = {}
    for target in ("ea", "kg", "l"):
        results[target] = run_regression(merged, target)
