"""
zone(김녕리/사계리/차귀도/위미) 단위 최종 위험도 산출물 생성.

zone_controlled_spatial_check.csv(zone_only vs zone_plus_detail 모두 r2<0,
세그먼트 세부 feature가 zone 정보 대비 추가 설명력이 없음)로 세그먼트 단위
위험도는 근거가 없고 zone 단위만 정직한 해상도라는 게 확정됐다. 이 스크립트부터는
세그먼트가 아니라 zone을 위험도 판단의 최소 단위로 삼는다.

만드는 것:
  1. data/processed/models/zone_risk_summary.csv
     - zone별 평균/중앙값 kg, risk_score(zone 평균 kg min-max), risk_grade
       (Low/Medium/High - 4개 zone을 평균 kg 기준 순위로 상/중/중/하 배정.
       zone이 4개뿐이라 분위수 계산이 안정적이지 않아 순위 배정이 더 정직함)
     - 계절별(봄/여름/가을/겨울) 평균 kg. 월별은 zone x month 셀당 실측
       이벤트가 0~8건으로 너무 희박해(월 그리드 참고) zone별 비교에는
       계절 단위만 쓴다. 월별 전체 추이(전 zone 합산)는 이벤트 수가 충분해
       seasonal_trend.png 상단 패널로 별도 확인.
     - train_risk_model.py가 채택한 최종 설정(group_event split, rainfall=
       exclude, extrap=exclude)을 그대로 재현해 zone별 테스트 성능(accuracy,
       macro F1)을 breakdown. 차귀도는 이 설정에서 wave_height_m이 100%
       결측이라(파고관측소가 실질적으로 중문/제주해협 2곳만 매핑되고 차귀도는
       비외삽 세그먼트에서도 매핑되는 파고관측소가 없음 - build_segment_features.py
       독스트링에 이미 기록된 현상) dropna 단계에서 전부 빠져 평가 자체가 불가능
       하다. 조용히 생략하지 않고 model_note로 이유를 남긴다.
     - avg_salinity_psu: src/analysis/build_chagwido_sagyeri_salinity.py가
       KODC 313-02 정점 표층 염분을 매칭한 결과(gap_days<=60 고신뢰 구간만
       평균)를 차귀도·사계리에만 채움 - YDW(저염수) 플룸이 서쪽/남서쪽
       해안에만 강하게 작용한다는 선행 연구(길범준, 2022) 근거로 김녕리·
       위미는 NaN 유지.

  2. data/processed/gis/segment_with_zone_risk.csv (OR-Tools 입력용)
     - segment_ai_features.csv를 segment_id로 dedup(zone 배정은 세그먼트당
       고정값이라 복제 행 중 아무거나 하나면 충분)한 뒤 zone_risk_summary의
       risk_score/grade를 join.

  3. docs/images/seasonal_trend.png
     - 위 패널 2개(전체 월별 추이 / zone별 계절 비교).
"""

import sys
import os
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, f1_score

matplotlib.rcParams["font.family"] = "AppleGothic"
matplotlib.rcParams["axes.unicode_minus"] = False
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.models.train_risk_model import (  # noqa: E402
    FINAL_SPLIT_METHOD,
    load_data,
    prepare_subset,
    split_data,
    train_and_eval,
)

TARGET_CSV = Path("data/processed/debris_weather_joined.csv")
SEGMENT_FEATURES_CSV = Path("data/processed/gis/segment_ai_features.csv")
SALINITY_CSV = Path("data/processed/gis/chagwido_sagyeri_salinity.csv")
ZONE_SUMMARY_CSV = Path("data/processed/models/zone_risk_summary.csv")
SEGMENT_ZONE_RISK_CSV = Path("data/processed/gis/segment_with_zone_risk.csv")
IMG_DIR = Path("docs/images")

RISK_GRADES = ["Low", "Medium", "High"]
FINAL_RAINFALL_MODE = "exclude"
FINAL_EXTRAP_MODE = "exclude"

SEASON_BY_MONTH = {
    12: "겨울", 1: "겨울", 2: "겨울",
    3: "봄", 4: "봄", 5: "봄",
    6: "여름", 7: "여름", 8: "여름",
    9: "가을", 10: "가을", 11: "가을",
}
SEASON_ORDER = ["봄", "여름", "가을", "겨울"]

# dataviz 스킬 참고 팔레트(categorical, 고정 순서) - zone 4개에 slot 1/2/8/5 배정
ZONE_COLORS = {
    "제주 김녕리": "#2a78d6",  # blue
    "제주 사계리": "#1baf7a",  # aqua
    "제주 차귀도": "#eb6834",  # orange
    "제주 위미": "#4a3aa7",   # violet
}
OVERALL_COLOR = "#2a78d6"


def load_zone_events() -> pd.DataFrame:
    df = pd.read_csv(TARGET_CSV, usecols=["zone", "date", "kg"], parse_dates=["date"])
    df["month"] = df["date"].dt.month
    df["season"] = df["month"].map(SEASON_BY_MONTH)
    return df


def compute_zone_stats(events: pd.DataFrame) -> pd.DataFrame:
    stats = events.groupby("zone")["kg"].agg(n_events="count", mean_kg="mean", median_kg="median").round(3)

    kg_min, kg_max = stats["mean_kg"].min(), stats["mean_kg"].max()
    stats["risk_score"] = ((stats["mean_kg"] - kg_min) / (kg_max - kg_min)).round(3)

    rank = stats["mean_kg"].rank(ascending=False, method="first")
    n = len(stats)
    grade = pd.Series(RISK_GRADES[1], index=stats.index)  # 기본 Medium
    grade[rank == 1] = "High"
    grade[rank == n] = "Low"
    stats["risk_grade"] = grade

    season_avg = events.groupby(["zone", "season"])["kg"].mean().unstack("season")[SEASON_ORDER].round(2)
    season_avg.columns = [f"{s}_avg_kg" for s in season_avg.columns]
    stats = stats.join(season_avg)
    stats["peak_season"] = season_avg.idxmax(axis=1).str.replace("_avg_kg", "", regex=False)

    return stats.reset_index()


def load_salinity_summary() -> pd.DataFrame:
    """차귀도·사계리만 값이 있는 KODC 313-02 표층 염분 매칭 결과
    (build_chagwido_sagyeri_salinity.py 산출물)를 zone별 평균으로 요약.
    나머지 zone(김녕리·위미)은 YDW 플룸 영향권 밖이라 이 파이프라인에도
    억지로 채우지 않고 merge 시 자연스럽게 NaN으로 남긴다."""
    if not SALINITY_CSV.exists():
        print(f"참고: {SALINITY_CSV}가 없어 salinity_psu는 전 zone NaN으로 남김 "
              "(먼저 src/analysis/build_chagwido_sagyeri_salinity.py를 실행할 것)")
        return pd.DataFrame(columns=["zone", "avg_salinity_psu"])

    matched = pd.read_csv(SALINITY_CSV)
    high_conf = matched[matched["gap_days"] <= 60]
    summary = high_conf.groupby("zone")["salinity_psu"].mean().round(3).rename("avg_salinity_psu").reset_index()
    return summary


def compute_zone_model_performance() -> pd.DataFrame:
    """train_risk_model.py 최종 채택 설정(group_event, rainfall=exclude, extrap=exclude)을
    그대로 재현해 zone별 test 성능을 breakdown. 채택 설정에서 dropna로 아예 빠지는
    zone(차귀도, wave_height_m 전량 결측)은 n_test=0에 이유를 남긴다."""
    df = load_data()
    sub, features = prepare_subset(df, FINAL_RAINFALL_MODE, FINAL_EXTRAP_MODE)
    X_train, X_test, y_train, y_test = split_data(sub, features, FINAL_SPLIT_METHOD)
    result = train_and_eval(X_train, X_test, y_train, y_test)

    zones_test = sub.loc[X_test.index, "matched_zone"]
    y_pred = pd.Series(result["y_pred"], index=result["y_test"].index)

    all_zones = df["matched_zone"].unique()
    rows = []
    for zone in all_zones:
        mask = zones_test == zone
        n_test = int(mask.sum())
        if n_test == 0:
            rows.append(
                {
                    "zone": zone,
                    "model_n_test": 0,
                    "model_accuracy": np.nan,
                    "model_macro_f1": np.nan,
                    "model_note": (
                        f"최종 설정({FINAL_SPLIT_METHOD}, rainfall={FINAL_RAINFALL_MODE}, "
                        f"extrap={FINAL_EXTRAP_MODE})에서 이 zone에 필요한 feature가 전량 결측이라 "
                        "평가 대상 행이 0건 (예: 차귀도는 비외삽 세그먼트에서도 매핑되는 파고관측소가 없어 "
                        "wave_height_m이 100% 결측 - build_segment_features.py 참고)"
                    ),
                }
            )
            continue
        acc = accuracy_score(result["y_test"][mask], y_pred[mask])
        f1 = f1_score(result["y_test"][mask], y_pred[mask], average="macro", zero_division=0)
        rows.append(
            {
                "zone": zone,
                "model_n_test": n_test,
                "model_accuracy": round(acc, 3),
                "model_macro_f1": round(f1, 3),
                "model_note": f"최종 설정({FINAL_SPLIT_METHOD}, rainfall={FINAL_RAINFALL_MODE}, extrap={FINAL_EXTRAP_MODE}) 기준",
            }
        )
    return pd.DataFrame(rows)


def build_segment_zone_risk(zone_stats: pd.DataFrame) -> pd.DataFrame:
    seg = pd.read_csv(SEGMENT_FEATURES_CSV, usecols=["segment_id", "lat", "lon", "matched_zone"])
    seg = seg.drop_duplicates("segment_id").rename(columns={"matched_zone": "zone"})

    risk_lookup = zone_stats.set_index("zone")[["risk_score", "risk_grade"]].rename(
        columns={"risk_score": "zone_risk_score", "risk_grade": "zone_risk_grade"}
    )
    result = seg.merge(risk_lookup, on="zone", how="left")
    return result[["segment_id", "lat", "lon", "zone", "zone_risk_score", "zone_risk_grade"]]


def plot_seasonal_trend(events: pd.DataFrame, zone_stats: pd.DataFrame) -> None:
    overall_monthly = events.groupby("month")["kg"].mean()
    peak_month = overall_monthly.idxmax()

    fig, axes = plt.subplots(2, 1, figsize=(9, 9))

    ax = axes[0]
    ax.plot(overall_monthly.index, overall_monthly.values, color=OVERALL_COLOR, linewidth=2, marker="o", markersize=5)
    ax.scatter([peak_month], [overall_monthly[peak_month]], color="#e34948", s=70, zorder=5)
    ax.annotate(
        f"{peak_month}월 피크 ({overall_monthly[peak_month]:.1f}kg)",
        xy=(peak_month, overall_monthly[peak_month]),
        xytext=(peak_month + 0.4, overall_monthly[peak_month] + 4),
        fontsize=10,
        color="#e34948",
    )
    ax.set_xticks(range(1, 13))
    ax.set_xlabel("월")
    ax.set_ylabel("평균 kg (전 zone 합산)")
    ax.set_title("전체 월별 평균 수거량 추이")
    ax.grid(axis="y", color="#e1e0d9", linewidth=0.8)
    ax.spines[["top", "right"]].set_visible(False)

    ax = axes[1]
    x = np.arange(len(SEASON_ORDER))
    zones = zone_stats["zone"].tolist()
    width = 0.8 / len(zones)
    for i, zone in enumerate(zones):
        row = zone_stats[zone_stats["zone"] == zone].iloc[0]
        values = [row[f"{s}_avg_kg"] for s in SEASON_ORDER]
        bars = ax.bar(
            x + i * width - 0.4 + width / 2,
            values,
            width=width,
            color=ZONE_COLORS.get(zone, "#898781"),
            label=zone,
        )
        ax.bar_label(bars, fmt="%.0f", fontsize=8, padding=2, color="#52514e")

    ax.set_xticks(x)
    ax.set_xticklabels(SEASON_ORDER)
    ax.set_ylabel("계절 평균 kg")
    ax.set_title("zone별 계절 평균 수거량 비교")
    ax.legend(frameon=False, fontsize=9)
    ax.grid(axis="y", color="#e1e0d9", linewidth=0.8)
    ax.spines[["top", "right"]].set_visible(False)

    plt.tight_layout()
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    plt.savefig(IMG_DIR / "seasonal_trend.png", dpi=120)
    plt.close(fig)
    print(f"→ {IMG_DIR / 'seasonal_trend.png'} 저장 완료")


def main() -> None:
    events = load_zone_events()

    print("=== zone별 실측 이벤트 요약 ===")
    zone_stats = compute_zone_stats(events)
    print(zone_stats.to_string(index=False))

    print("\n=== zone별 group_event 모델 성능 breakdown (최종 채택 설정 재현) ===")
    perf = compute_zone_model_performance()
    print(perf.to_string(index=False))

    zone_stats = zone_stats.merge(perf, on="zone", how="left")

    salinity = load_salinity_summary()
    zone_stats = zone_stats.merge(salinity, on="zone", how="left")

    ZONE_SUMMARY_CSV.parent.mkdir(parents=True, exist_ok=True)
    zone_stats.to_csv(ZONE_SUMMARY_CSV, index=False, encoding="utf-8-sig")
    print(f"\n→ {ZONE_SUMMARY_CSV} 저장 완료")

    seg_risk = build_segment_zone_risk(zone_stats)
    SEGMENT_ZONE_RISK_CSV.parent.mkdir(parents=True, exist_ok=True)
    seg_risk.to_csv(SEGMENT_ZONE_RISK_CSV, index=False, encoding="utf-8-sig")
    print(f"→ {SEGMENT_ZONE_RISK_CSV} 저장 완료 ({len(seg_risk)}개 세그먼트)")

    plot_seasonal_trend(events, zone_stats)


if __name__ == "__main__":
    main()
