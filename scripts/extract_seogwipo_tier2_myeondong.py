"""
서귀포시_읍면동별_월별_해양쓰레기_수거량_2024-2026_.csv에는 우리 4개 zone에 들어있는
안덕면(사계리)·남원읍(위미) 외에도 10개 읍면동(대정읍·성산읍·표선면·송산동·천지동·
효돈동·대륜동·대천동·중문동·예래동)이 더 있다. 지금 당장 config.py/모델에 반영하지는
않지만(요청서 원문: "이번엔 config.py에 반영은 안 해도 됨"), 나중에 Tier 2(4개 zone ->
14개+ 읍면동 확장) 우선순위 추천에 쓸 수 있도록 전체를 별도 CSV로 저장해둔다.

사용법: python scripts/extract_seogwipo_tier2_myeondong.py
출력: data/processed/optimization/seogwipo_all_myeondong_monthly_tonnage.csv
"""

from pathlib import Path

import pandas as pd

RAW_CSV = Path("data/raw/seogwipo/서귀포시_읍면동별_월별_해양쓰레기_수거량_2024-2026_.csv")
OUTPUT_CSV = Path("data/processed/optimization/seogwipo_all_myeondong_monthly_tonnage.csv")
MONTH_COLS = [f"{m}월" for m in range(1, 13)]

# 우리 4개 zone에 이미 매핑된 2개 읍면동(config.ZONE_TO_MYEON 참고) - 제외 대상이 아니라
# 그냥 "이미 config.py에 반영됨" 표시용으로 남겨둔다.
ALREADY_MAPPED = {"안덕면": "제주 사계리", "남원읍": "제주 위미"}


def main() -> None:
    df = pd.read_csv(RAW_CSV, encoding="utf-8-sig")
    for col in MONTH_COLS:
        df[col] = pd.to_numeric(
            df[col].astype(str).str.replace(",", "", regex=False).replace("-", pd.NA).replace("nan", pd.NA),
            errors="coerce",
        )
    df["연간합계(톤)"] = df[MONTH_COLS].sum(axis=1, skipna=True).round(1)
    df["이미_반영된_zone"] = df["읍면동"].map(ALREADY_MAPPED).fillna("")

    myeondong = sorted(df["읍면동"].unique())
    print(f"CSV에 있는 읍면동 {len(myeondong)}개: {myeondong}")
    print(f"이미 config.py에 반영됨: {list(ALREADY_MAPPED.keys())}")
    print(f"Tier 2 확장 후보(아직 미반영): {[m for m in myeondong if m not in ALREADY_MAPPED]}")

    # ⚠️ 데이터 이상치로 보이는 값 - 고치지 않고 그대로 저장하되 콘솔에 경고만 남긴다
    # (원본 CSV 값을 임의로 수정하지 않는다는 프로젝트 방침).
    anomalies = []
    seongsan_2026 = df[(df["읍면동"] == "성산읍") & (df["연도"] == 2026)]
    if not seongsan_2026.empty:
        vals = seongsan_2026[["3월", "4월", "5월", "6월"]].iloc[0]
        if vals.max() > 200:  # 다른 연도/읍면동 대비 한 자릿수~두 자릿수 배 수준
            anomalies.append(
                f"성산읍 2026년 3~6월값이 다른 연도(2024~2025년 4.8~53.6톤 수준) 대비 "
                f"비정상적으로 큼: {vals.to_dict()} - 단위 오류(예: 누계 vs 월별) 의심, 원본 미확인"
            )
    hyoodon_2026_apr = df[(df["읍면동"] == "효돈동") & (df["연도"] == 2026)]
    if not hyoodon_2026_apr.empty:
        v = hyoodon_2026_apr["4월"].iloc[0]
        if pd.notna(v) and v > 50:
            anomalies.append(
                f"효돈동 2026년 4월값({v}톤)이 같은 읍면동 다른 달(0.4~3.6톤 수준) 대비 "
                f"비정상적으로 큼 - 입력 오류 의심, 원본 미확인"
            )
    if anomalies:
        print("\n⚠️ 이상치 의심 값(원본 그대로 저장했음, 사용 시 원본 재확인 필요):")
        for a in anomalies:
            print(f"  - {a}")

    OUTPUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUTPUT_CSV, index=False, encoding="utf-8-sig")
    print(f"\n→ {OUTPUT_CSV} 저장 완료 ({len(df)}행, {len(myeondong)}개 읍면동 x 3개년)")


if __name__ == "__main__":
    main()
