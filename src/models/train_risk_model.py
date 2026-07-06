"""
세그먼트 단위 해양쓰레기 집적 위험도(kg_risk_grade: Low/Medium/High) 분류 모델.

data/processed/gis/segment_ai_features.csv(세그먼트 1,304개가 zone별 실측
날짜만큼 복제된 59,269행)를 입력으로 Random Forest 분류기를 학습하되,
아래 3가지 축을 조합(2 x 3 x 2 = 12가지)해서 전부 학습/평가하고
data/processed/models/risk_model_comparison.csv로 비교표를 남긴다.

축 1) split 방식: random split vs group split. 처음엔 segment_id를 그룹
      키로 잡았는데, 실제로 돌려보니 random/group 구분 없이 macro F1이
      전부 1.000이 나와 조사해본 결과 - 한 zone 안에서도 수백 개
      세그먼트가 nearest_weather/wave/tide_station 조합이 겹쳐서, 같은
      날짜엔 사실상 2~4개의 서로 다른 feature 조합만 존재하고 나머지는
      전부 그 복제본임(타깃도 zone+date 단위로 동일하게 복제됐으니 당연히
      같음). segment_id만 그룹 키로 쓰면 "같은 실측 이벤트"의 다른 복제
      세그먼트가 train/test에 나뉘어 들어가는 걸 막지 못해 여전히 누수가
      남는다. 그래서 진짜 독립적인 관측 단위인 (matched_zone, date) 조합을
      그룹 키로 쓰는 group_event를 추가하고, segment_id 기준(group_segment)과
      나란히 비교한다. group_event가 진짜 seen/unseen 이벤트를 나누는
      기준이라 최종 채택 모델의 성능 판단 기준으로 삼는다.
축 2) 강수량(rainfall) 처리: include(원값) / exclude(제외) / flag_only
      (rainfall_missing 결측 여부만 binary로 사용)
축 3) 원거리(외삽) 세그먼트 처리: include_flag(전체 학습에 포함하고
      is_extrapolated를 feature로 추가) vs exclude(아예 제외)
      - zone_dist_km > EXTRAP_THRESHOLD_KM(20km, 전체 세그먼트 zone_dist_km
        분포의 75분위수 부근 - 추자도 등 부속도서가 몰려있는 구간)인
        세그먼트는 4개 관측 zone 중 하나에 억지로 매칭된 것이라 실측
        기반이라 보기 어려움.

최종 채택 기준(스크립트 마지막에 로그로 출력):
  - split은 항상 group_event 채택(진짜 unseen 이벤트 기준 평가만 실제
    성능으로 인정 - random/group_segment는 비교용으로만 남김).
  - 강수량은 (group_event, 외삽 제외) 기준으로 include 대비 exclude의
    macro F1 차이가 RAINFALL_DIFF_THRESHOLD(2%p) 이내면 exclude를 채택.
    다만 flag_only가 exclude보다 유의미하게 낫다면 flag_only를 채택.
  - 외삽 처리는 (group_event, 위에서 정한 rainfall 방식) 기준으로
    include_flag/exclude 중 macro F1이 더 높은 쪽을 채택.
"""

import sys
import os
from pathlib import Path
from typing import Dict, List, Tuple

import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
from sklearn.model_selection import GroupShuffleSplit, train_test_split

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

INPUT_CSV = Path("data/processed/gis/segment_ai_features.csv")
COMPARISON_CSV = Path("data/processed/models/risk_model_comparison.csv")
EXTRAP_CSV = Path("data/processed/gis/extrapolated_segments.csv")

TARGET = "kg_risk_grade"
RISK_LABELS = ["Low", "Medium", "High"]

BASE_FEATURES = [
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

RAINFALL_MODES = ["include", "exclude", "flag_only"]
SPLIT_METHODS = ["random", "group_segment", "group_event"]
EXTRAP_MODES = ["include_flag", "exclude"]
FINAL_SPLIT_METHOD = "group_event"

EXTRAP_THRESHOLD_KM = 20.0  # 전체 세그먼트 zone_dist_km 75분위수(~21.3km) 부근
RAINFALL_DIFF_THRESHOLD = 0.02  # macro F1 기준 2%p

TEST_SIZE = 0.2
RANDOM_STATE = 42


def load_data() -> pd.DataFrame:
    df = pd.read_csv(INPUT_CSV)
    df["rainfall_missing"] = df["rainfall"].isna().astype(int)
    df["is_extrapolated"] = (df["zone_dist_km"] > EXTRAP_THRESHOLD_KM).astype(int)
    return df


def save_extrapolated_segment_list(df: pd.DataFrame) -> None:
    seg_level = df.drop_duplicates("segment_id")[["segment_id", "sgg_name", "zone_dist_km", "matched_zone"]]
    extrapolated = seg_level[seg_level["zone_dist_km"] > EXTRAP_THRESHOLD_KM].sort_values(
        "zone_dist_km", ascending=False
    )
    print(
        f"\n외삽(미관측) 세그먼트: {len(extrapolated)}개 / 전체 {len(seg_level)}개 "
        f"(zone_dist_km > {EXTRAP_THRESHOLD_KM}km 기준)"
    )
    print(extrapolated["matched_zone"].value_counts().to_string())

    EXTRAP_CSV.parent.mkdir(parents=True, exist_ok=True)
    extrapolated.to_csv(EXTRAP_CSV, index=False, encoding="utf-8-sig")
    print(f"→ {EXTRAP_CSV} 저장 완료")


def get_feature_columns(rainfall_mode: str, extrap_mode: str) -> List[str]:
    features = list(BASE_FEATURES)
    if rainfall_mode == "include":
        features.append("rainfall")
    elif rainfall_mode == "flag_only":
        features.append("rainfall_missing")
    if extrap_mode == "include_flag":
        features.append("is_extrapolated")
    return features


def prepare_subset(df: pd.DataFrame, rainfall_mode: str, extrap_mode: str) -> Tuple[pd.DataFrame, List[str]]:
    subset = df if extrap_mode == "include_flag" else df[df["is_extrapolated"] == 0]
    features = get_feature_columns(rainfall_mode, extrap_mode)
    key_cols = [c for c in [TARGET, "segment_id", "matched_zone", "date"] if c not in features]
    sub = subset[features + key_cols].dropna()
    return sub, features


def split_data(
    sub: pd.DataFrame, features: List[str], split_method: str, target: str = TARGET
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.Series, pd.Series]:
    X = sub[features]
    y = sub[target]

    if split_method == "random":
        return train_test_split(X, y, test_size=TEST_SIZE, random_state=RANDOM_STATE)

    if split_method == "group_segment":
        groups = sub["segment_id"]
    elif split_method == "group_event":
        # 진짜 독립 관측 단위: 같은 (zone, date) 실측 이벤트는 세그먼트가 여러 개라도
        # 통째로 train 또는 test 한쪽에만 들어가야 leakage가 없음
        groups = sub["matched_zone"].astype(str) + "__" + sub["date"].astype(str)
    else:
        raise ValueError(f"알 수 없는 split_method: {split_method}")

    splitter = GroupShuffleSplit(n_splits=1, test_size=TEST_SIZE, random_state=RANDOM_STATE)
    train_idx, test_idx = next(splitter.split(X, y, groups=groups))
    return X.iloc[train_idx], X.iloc[test_idx], y.iloc[train_idx], y.iloc[test_idx]


def train_and_eval(
    X_train: pd.DataFrame, X_test: pd.DataFrame, y_train: pd.Series, y_test: pd.Series
) -> Dict[str, object]:
    model = RandomForestClassifier(random_state=RANDOM_STATE)
    model.fit(X_train, y_train)
    y_pred = model.predict(X_test)

    return {
        "model": model,
        "y_test": y_test,
        "y_pred": y_pred,
        "accuracy": accuracy_score(y_test, y_pred),
        "macro_f1": f1_score(y_test, y_pred, average="macro", zero_division=0),
    }


def run_all_combinations(df: pd.DataFrame) -> Tuple[pd.DataFrame, Dict[Tuple[str, str, str], Dict[str, object]]]:
    rows = []
    fitted: Dict[Tuple[str, str, str], Dict[str, object]] = {}

    for extrap_mode in EXTRAP_MODES:
        for rainfall_mode in RAINFALL_MODES:
            sub, features = prepare_subset(df, rainfall_mode, extrap_mode)
            for split_method in SPLIT_METHODS:
                X_train, X_test, y_train, y_test = split_data(sub, features, split_method)
                result = train_and_eval(X_train, X_test, y_train, y_test)

                key = (split_method, rainfall_mode, extrap_mode)
                fitted[key] = result
                rows.append(
                    {
                        "split_method": split_method,
                        "rainfall_mode": rainfall_mode,
                        "extrap_mode": extrap_mode,
                        "n_features": len(features),
                        "n_train": len(X_train),
                        "n_test": len(X_test),
                        "accuracy": result["accuracy"],
                        "macro_f1": result["macro_f1"],
                    }
                )
                print(
                    f"  [{split_method:>6} | rainfall={rainfall_mode:<9} | extrap={extrap_mode:<12}] "
                    f"n_train={len(X_train):>6} n_test={len(X_test):>5} "
                    f"acc={result['accuracy']:.3f} macro_f1={result['macro_f1']:.3f}"
                )

    return pd.DataFrame(rows), fitted


def print_leakage_gap(comparison: pd.DataFrame) -> None:
    print("\n=== random / group_segment / group_event split 비교 (성능 차이 = leakage 규모) ===")
    pivot = comparison.pivot_table(
        index=["rainfall_mode", "extrap_mode"], columns="split_method", values="macro_f1"
    )
    pivot["gap(random-group_event)"] = pivot["random"] - pivot["group_event"]
    pivot["gap(group_segment-group_event)"] = pivot["group_segment"] - pivot["group_event"]
    print(pivot.round(3).to_string())


def decide_rainfall_mode(comparison: pd.DataFrame) -> Tuple[str, str]:
    ref = comparison[
        (comparison["split_method"] == FINAL_SPLIT_METHOD) & (comparison["extrap_mode"] == "exclude")
    ]
    f1 = ref.set_index("rainfall_mode")["macro_f1"]

    diff_include_exclude = f1["include"] - f1["exclude"]
    diff_flag_exclude = f1["flag_only"] - f1["exclude"]

    if diff_flag_exclude > RAINFALL_DIFF_THRESHOLD and f1["flag_only"] >= f1["include"]:
        chosen = "flag_only"
        reason = (
            f"flag_only가 exclude 대비 macro F1 +{diff_flag_exclude:.3f}로 임계값({RAINFALL_DIFF_THRESHOLD}) "
            f"초과, 결측 자체를 feature로 쓰는 게 원값 포함(include, f1={f1['include']:.3f})보다 효율적"
        )
    elif abs(diff_include_exclude) <= RAINFALL_DIFF_THRESHOLD:
        chosen = "exclude"
        reason = (
            f"include vs exclude macro F1 차이 {diff_include_exclude:+.3f}로 임계값"
            f"(±{RAINFALL_DIFF_THRESHOLD}) 이내 - 결측률(baseline 79.8%)이 큰데 성능 기여는 미미해 제외"
        )
    elif diff_include_exclude > RAINFALL_DIFF_THRESHOLD:
        chosen = "include"
        reason = f"include가 exclude 대비 macro F1 {diff_include_exclude:+.3f}로 임계값 초과 - 포함 유지"
    else:
        chosen = "exclude"
        reason = (
            f"exclude가 include 대비 macro F1 {-diff_include_exclude:+.3f}만큼 더 나음 "
            f"(임계값 초과) - include는 결측률이 높아 오히려 성능을 깎아먹는 것으로 판단, 제외"
        )

    print(f"\n=== 강수량 처리 결정 (기준: {FINAL_SPLIT_METHOD}, 외삽 제외) ===")
    print(f1.round(3).to_string())
    print(f"채택: {chosen} ({reason})")
    return chosen, reason


def decide_extrap_mode(comparison: pd.DataFrame, rainfall_mode: str) -> Tuple[str, str]:
    ref = comparison[
        (comparison["split_method"] == FINAL_SPLIT_METHOD) & (comparison["rainfall_mode"] == rainfall_mode)
    ]
    f1 = ref.set_index("extrap_mode")["macro_f1"]

    chosen = f1.idxmax()
    diff = f1["include_flag"] - f1["exclude"]
    reason = (
        f"macro F1 include_flag={f1['include_flag']:.3f} vs exclude={f1['exclude']:.3f} "
        f"(차이 {diff:+.3f}) 중 높은 쪽 채택"
    )

    print(f"\n=== 외삽 처리 결정 (기준: {FINAL_SPLIT_METHOD}, rainfall_mode={rainfall_mode}) ===")
    print(f1.round(3).to_string())
    print(f"채택: {chosen} ({reason})")
    return chosen, reason


def print_final_report(
    fitted: Dict[Tuple[str, str, str], Dict[str, object]],
    final_key: Tuple[str, str, str],
    features: List[str],
) -> None:
    result = fitted[final_key]
    split_method, rainfall_mode, extrap_mode = final_key

    print("\n" + "=" * 60)
    print("최종 채택 모델")
    print("=" * 60)
    print(f"split_method={split_method}, rainfall_mode={rainfall_mode}, extrap_mode={extrap_mode}")
    print(f"accuracy={result['accuracy']:.3f}, macro_f1={result['macro_f1']:.3f}")

    print("\nclassification report:")
    print(classification_report(result["y_test"], result["y_pred"], zero_division=0))

    print("confusion matrix (행=실제, 열=예측):")
    cm = confusion_matrix(result["y_test"], result["y_pred"], labels=RISK_LABELS)
    print(pd.DataFrame(cm, index=RISK_LABELS, columns=RISK_LABELS))

    importances = pd.Series(result["model"].feature_importances_, index=features).sort_values(ascending=False)
    print("\nfeature importance:")
    print(importances.to_string())


def main() -> None:
    df = load_data()
    save_extrapolated_segment_list(df)

    print("\n=== 12가지 조합 학습/평가 (split x rainfall x extrap) ===")
    comparison, fitted = run_all_combinations(df)

    COMPARISON_CSV.parent.mkdir(parents=True, exist_ok=True)
    comparison.to_csv(COMPARISON_CSV, index=False, encoding="utf-8-sig")
    print(f"\n→ {COMPARISON_CSV} 저장 완료")

    print_leakage_gap(comparison)

    rainfall_mode, rainfall_reason = decide_rainfall_mode(comparison)
    extrap_mode, extrap_reason = decide_extrap_mode(comparison, rainfall_mode)

    final_key = (FINAL_SPLIT_METHOD, rainfall_mode, extrap_mode)
    final_features = get_feature_columns(rainfall_mode, extrap_mode)
    print_final_report(fitted, final_key, final_features)

    final_row = comparison.set_index(["split_method", "rainfall_mode", "extrap_mode"]).loc[final_key]

    print("\n" + "=" * 60)
    print("요약")
    print("=" * 60)
    print(f"- split: {FINAL_SPLIT_METHOD} 채택 (random/group_segment는 leakage로 성능이 부풀려짐, 위 gap 표 참고)")
    print(f"- 강수량: {rainfall_mode} 채택 ({rainfall_reason})")
    print(f"- 외삽 세그먼트: {extrap_mode} 채택 ({extrap_reason})")
    print(
        f"- 최종 성능: accuracy={final_row['accuracy']:.3f}, macro_f1={final_row['macro_f1']:.3f} "
        f"(n_train={int(final_row['n_train'])}, n_test={int(final_row['n_test'])})"
    )


if __name__ == "__main__":
    main()
