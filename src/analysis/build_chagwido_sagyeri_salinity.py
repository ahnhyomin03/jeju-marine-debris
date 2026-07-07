"""
차귀도·사계리 zone에 KODC 정선해양관측 313-02 정점 표층 염분(psu)을 매칭.

배경: 차귀도(2010~2014 실측)는 KHOA 파고관측소 3곳(전부 2015년 시작)과
시기가 안 겹쳐 파고 feature가 100% 결측이었음(docs/chagwido_wave_gap_investigation.md
참고). 대신 313-02 정점(33.4067N, 126.0E, 차귀도까지 24.4km)의 실측 염분으로
대체 - 선행 연구(길범준, 2022)에 따르면 저염수(YDW) 플룸이 제주 서쪽/남서쪽
해안(차귀도·사계리)에 강하게 작용하고 동쪽(김녕리)엔 약하므로, 이 두 zone에만
적용하고 김녕리·위미는 NaN으로 둔다(억지 대입 금지).

원본 파일 2개(같은 313-02 정점, 기간만 다름, 날짜 겹침 없음 확인됨):
  - data/raw/정선해양관측_313-02/정선해양 관측자료.csv       (2010-02-10 ~ 2014-12-28, 차귀도용)
  - data/raw/정선해양관측_313-02/사계리 정선해양 관측자료.csv (2015-03-08 ~ 2019-12-16, 사계리용)
두 파일 다 헤더에 위도/경도 컬럼 값이 뒤바뀌어 있음(위도 칸에 126, 경도 칸에
33.4x가 들어있음) - 실제 좌표(STATION_LAT/LON)는 하드코딩해서 사용.

매칭 방식: 실측 이벤트 날짜가 염분 관측기간 내부면 앞뒤 관측치로 선형보간,
바깥이면(관측 시작 전/종료 후) 가장 가까운 끝값으로 외삽하되 반드시
match_method="extrapolated_*"로 표시하고 gap_days(관측일과의 거리)를 남긴다.
관측 간격 자체가 2~4개월이라 보간이어도 실제 관측일과 최대 1~2개월
떨어져 있을 수 있음 - gap_days로 항상 확인 가능하게 함.

사계리는 2020~2023년 이벤트 24건이 염분 관측 종료(2019-12-16) 이후라
전부 extrapolated_after로 표시됨(최대 갭 약 4년) - 상관관계 해석 시
반드시 gap_days 필터링해서 봐야 함(고신뢰 구간: gap_days<=60).
"""

import sys
import os
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

SALINITY_FILES = [
    Path("data/raw/정선해양관측_313-02/정선해양 관측자료.csv"),
    Path("data/raw/정선해양관측_313-02/사계리 정선해양 관측자료.csv"),
]
TARGET_CSV = Path("data/processed/debris_weather_joined.csv")
OUTPUT_CSV = Path("data/processed/gis/chagwido_sagyeri_salinity.csv")

TARGET_ZONES = ["제주 차귀도", "제주 사계리"]
STATION_ID = "313-02"
STATION_LAT, STATION_LON = 33.4067, 126.0  # 원본 헤더의 위도/경도 컬럼이 뒤바뀌어 있어 하드코딩

HIGH_CONFIDENCE_GAP_DAYS = 60  # 관측 간격(2~4개월)의 절반 수준 - 이 이내만 "신뢰 가능"
LOW_SALINITY_THRESHOLD = 32.5  # YDW(저염수) 플룸 존재 추정 컷오프


def load_surface_salinity() -> pd.Series:
    frames = []
    for path in SALINITY_FILES:
        raw = pd.read_csv(path, skiprows=7, encoding="utf-8-sig", index_col=False)
        surf = raw[raw["관측수심(m)"] == 0].copy()
        surf["date"] = pd.to_datetime(surf["관측일시(KST)"])
        frames.append(surf[["date", "염분(psu)"]])

    combined = pd.concat(frames, ignore_index=True)
    dup = combined["date"].duplicated().sum()
    if dup:
        raise ValueError(f"두 원본 파일 사이에 날짜 중복 {dup}건 발견 - 확인 필요")

    combined = combined.sort_values("date").reset_index(drop=True)
    print(
        f"염분 표층 관측 {len(combined)}건 통합 "
        f"({combined['date'].min().date()} ~ {combined['date'].max().date()})"
    )
    return combined.set_index("date")["염분(psu)"]


def match_one(event_date: pd.Timestamp, sal: pd.Series) -> dict:
    dates = sal.index
    values = sal.values

    if event_date <= dates[0]:
        gap = (dates[0] - event_date).days
        return {"salinity_psu": values[0], "match_method": "extrapolated_before", "gap_days": gap, "bracket_span_days": None}
    if event_date >= dates[-1]:
        gap = (event_date - dates[-1]).days
        return {"salinity_psu": values[-1], "match_method": "extrapolated_after", "gap_days": gap, "bracket_span_days": None}

    idx = dates.searchsorted(event_date)
    left_date, right_date = dates[idx - 1], dates[idx]
    left_val, right_val = values[idx - 1], values[idx]

    if event_date == left_date:
        return {"salinity_psu": left_val, "match_method": "exact", "gap_days": 0, "bracket_span_days": None}
    if event_date == right_date:
        return {"salinity_psu": right_val, "match_method": "exact", "gap_days": 0, "bracket_span_days": None}

    span_days = (right_date - left_date).days
    frac = (event_date - left_date) / (right_date - left_date)
    interp_val = left_val + frac * (right_val - left_val)
    gap = min((event_date - left_date).days, (right_date - event_date).days)
    return {
        "salinity_psu": round(float(interp_val), 3),
        "match_method": "interpolated",
        "gap_days": gap,
        "bracket_span_days": span_days,
    }


def build_matched_table(sal: pd.Series) -> pd.DataFrame:
    events = pd.read_csv(TARGET_CSV, usecols=["zone", "date", "kg"], parse_dates=["date"])
    events = events[events["zone"].isin(TARGET_ZONES)].sort_values(["zone", "date"]).reset_index(drop=True)

    rows = []
    for _, ev in events.iterrows():
        match = match_one(ev["date"], sal)
        rows.append({"zone": ev["zone"], "date": ev["date"], "kg": ev["kg"], **match})

    result = pd.DataFrame(rows)

    print("\n=== 매칭 방식 breakdown (zone별) ===")
    print(result.groupby(["zone", "match_method"]).size().unstack(fill_value=0))

    interp = result[result["match_method"] == "interpolated"]
    if len(interp):
        print(
            f"\n보간된 {len(interp)}건의 관측 간격(bracket_span_days) - "
            f"평균 {interp['bracket_span_days'].mean():.0f}일, "
            f"최대 {interp['bracket_span_days'].max()}일 "
            "(관측 자체가 2~4개월 간격이라 보간해도 실제 관측일과 수십 일 떨어질 수 있음)"
        )

    extrap = result[result["match_method"].str.startswith("extrapolated")]
    if len(extrap):
        print(
            f"\n외삽된 {len(extrap)}건의 gap_days - 평균 {extrap['gap_days'].mean():.0f}일, "
            f"최대 {extrap['gap_days'].max()}일 (특히 사계리 2020년 이후 이벤트는 "
            "염분 관측 종료 이후라 수년 단위로 외삽됨 - 신뢰도 낮음)"
        )

    return result


def analyze_correlation(matched: pd.DataFrame) -> None:
    print("\n" + "=" * 60)
    print("salinity_psu vs kg 상관관계 (zone별)")
    print("=" * 60)

    for zone in TARGET_ZONES:
        sub = matched[(matched["zone"] == zone) & matched["kg"].notna()]
        dropped = (matched["zone"] == zone).sum() - len(sub)
        high_conf = sub[sub["gap_days"] <= HIGH_CONFIDENCE_GAP_DAYS]

        note = f" (kg 결측 {dropped}건 제외)" if dropped else ""
        print(f"\n--- {zone} (전체 n={len(sub)}{note}, 고신뢰 gap<={HIGH_CONFIDENCE_GAP_DAYS}일 n={len(high_conf)}) ---")

        for label, df in [("전체", sub), (f"고신뢰(gap<={HIGH_CONFIDENCE_GAP_DAYS}일)", high_conf)]:
            if len(df) < 3:
                print(f"  [{label}] 표본 {len(df)}건 - 상관계수 계산 불가(최소 3건 필요)")
                continue
            pearson_r, pearson_p = stats.pearsonr(df["salinity_psu"], df["kg"])
            spearman_r, spearman_p = stats.spearmanr(df["salinity_psu"], df["kg"])
            print(
                f"  [{label}] n={len(df)} Pearson r={pearson_r:+.3f}(p={pearson_p:.3f}) "
                f"Spearman r={spearman_r:+.3f}(p={spearman_p:.3f})"
            )

        for label, df in [("전체", sub), (f"고신뢰(gap<={HIGH_CONFIDENCE_GAP_DAYS}일)", high_conf)]:
            low = df[df["salinity_psu"] < LOW_SALINITY_THRESHOLD]["kg"]
            high = df[df["salinity_psu"] >= LOW_SALINITY_THRESHOLD]["kg"]
            if len(low) == 0 or len(high) == 0:
                print(f"  [{label}] 저염분(<{LOW_SALINITY_THRESHOLD}psu)/고염분 그룹 중 한쪽이 비어 비교 불가")
                continue
            print(
                f"  [{label}] 저염분(<{LOW_SALINITY_THRESHOLD}psu, n={len(low)}) 평균 kg={low.mean():.1f} vs "
                f"고염분(n={len(high)}) 평균 kg={high.mean():.1f}"
            )


def main() -> None:
    sal = load_surface_salinity()
    matched = build_matched_table(sal)

    OUTPUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    matched.to_csv(OUTPUT_CSV, index=False, encoding="utf-8-sig")
    print(f"\n→ {OUTPUT_CSV} 저장 완료 ({len(matched)}행)")

    analyze_correlation(matched)


if __name__ == "__main__":
    main()
