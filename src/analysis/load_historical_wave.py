"""
KHOA 해양관측부이 과거 실측 파고 데이터 통합 (2015~2025).
data/raw/제주남부, 제주해협, 중문해수욕장 3개 폴더의 연도별 원본 txt를
합쳐서 data/processed/wave_historical_merged.csv로 저장.

주의: 3개 관측소 모두 원본 헤더 구성이 연도별로 다름(염분 컬럼 유무,
"(16points)" 방위 컬럼 유무 등) - src/utils/parse_ocean_txt.py가
키워드 기반으로 흡수함. 유의파고/최대파고 컬럼명 자체(예: "(MOSE.HF)"
접미사 유무)는 관측소마다 다르지만 내용은 동일한 의미로 확인됨.
"""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.utils.parse_ocean_txt import load_station_folder

STATIONS = {
    "제주남부": "data/raw/제주남부",
    "제주해협": "data/raw/제주해협",
    "중문해수욕장": "data/raw/중문해수욕장",
}

OUTPUT_PATH = "data/processed/wave_historical_merged.csv"


def load_all_wave_data():
    frames = []
    for station_name, folder in STATIONS.items():
        print(f"=== {station_name} ({folder}) ===")
        df = load_station_folder(folder, station_name)
        print(f"  {len(df)}행 로드")
        frames.append(df)
    import pandas as pd
    merged = pd.concat(frames, ignore_index=True)
    return merged


if __name__ == "__main__":
    merged = load_all_wave_data()
    merged = merged.sort_values(["station", "datetime"]).reset_index(drop=True)
    merged.to_csv(OUTPUT_PATH, index=False, encoding="utf-8-sig")
    print(f"\n총 {len(merged)}행 → {OUTPUT_PATH} 저장 완료")
    print(merged.groupby("station")["datetime"].agg(["min", "max", "count"]))
    print("\n유의파고 결측률(관측소별):")
    print(merged.groupby("station")["wave_height_m"].apply(lambda s: s.isna().mean()))
