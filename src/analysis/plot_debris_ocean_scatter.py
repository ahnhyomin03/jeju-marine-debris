"""
join_debris_ocean_data.py의 결과(data/processed/debris_ocean_joined.csv)로
파고/조위와 쓰레기량(개수·무게·부피) 산점도를 그려서 docs/images/에 저장.
"""

import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

# macOS 한글 폰트 (없으면 한글이 네모(tofu)로 깨져서 나옴)
matplotlib.rcParams["font.family"] = "AppleGothic"
matplotlib.rcParams["axes.unicode_minus"] = False

INPUT_CSV = "data/processed/debris_ocean_joined.csv"
OUTPUT_PATH = "docs/images/debris_ocean_scatter.png"


def plot_scatter():
    df = pd.read_csv(INPUT_CSV, parse_dates=["date"])

    fig, axes = plt.subplots(2, 3, figsize=(15, 8))
    x_vars = [("wave_height_m", "유의파고 (m)"), ("tide_cm", "조위 (cm)")]
    y_vars = [("ea", "쓰레기 개수(ea)"), ("kg", "쓰레기 무게(kg)"), ("l", "쓰레기 부피(l)")]

    for i, (xcol, xlabel) in enumerate(x_vars):
        for j, (ycol, ylabel) in enumerate(y_vars):
            ax = axes[i][j]
            sub = df[[xcol, ycol, "zone"]].dropna()
            for zone, g in sub.groupby("zone"):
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
    plt.savefig(OUTPUT_PATH, dpi=120)
    print(f"저장 완료: {OUTPUT_PATH}")


if __name__ == "__main__":
    plot_scatter()
