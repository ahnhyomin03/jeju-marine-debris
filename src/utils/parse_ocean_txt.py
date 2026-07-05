"""
KHOA 해양관측 원본 txt(관측소별 연도 파일, data/raw/{관측소명}/*.txt) 공용 파서.

실제 파일들을 열어본 결과 확인된 특징 (연도/관측소별로 제각각이라 주의 필요):
- 인코딩이 파일마다 다름 (cp949 / utf-8-sig 혼재, 같은 관측소도 연도별로 다름)
  → 여러 인코딩을 순서대로 시도해서 성공하는 것을 사용.
- 컬럼 구성이 연도별로 다름 (염분(PSU) 컬럼 있다 없다, "(16points)" 방위
  텍스트 컬럼 있다 없다, 유의파고 라벨이 "(MOSE.HF)" 접미사가 붙거나 안 붙거나).
  → 컬럼 위치가 아니라 헤더 텍스트에 포함된 키워드로 찾아서 사용.
- 결측값은 "-" 문자열로 표기됨 → NaN으로 변환.
- 날짜 형식도 파일마다 다름 ("2023/01/01 00:00:00" vs "2015-01-01 00:00:00").
- 헤더 첫 3줄에 관측소명/위도/경도가 있고, 관측소 좌표가 연도에 따라
  바뀐 경우도 있음 (예: 제주해협은 2019→2020 사이 좌표가 변경됨).
  → 파일마다 개별적으로 좌표를 읽어서 기록.
"""

import glob
import pandas as pd

ENCODINGS = ("cp949", "utf-8-sig", "utf-8")


def _detect_encoding(path: str) -> str:
    for enc in ENCODINGS:
        try:
            with open(path, encoding=enc) as f:
                f.read()
            return enc
        except UnicodeDecodeError:
            continue
    raise ValueError(f"인코딩을 확인할 수 없음: {path}")


def _find_column(columns, keyword: str):
    """헤더 컬럼명 중 keyword를 포함하는 첫 번째 컬럼명을 반환. 없으면 None."""
    for col in columns:
        if keyword in str(col):
            return col
    return None


def read_station_file(path: str) -> pd.DataFrame:
    """
    관측소 원본 txt 파일 하나를 읽어서 정규화된 DataFrame으로 반환.

    반환 컬럼: datetime, tide_cm, wave_height_m, wave_period_sec,
    max_wave_height_m, max_wave_period_sec, station_lat, station_lon.
    해당 파일 헤더에 없는 컬럼은 애초에 만들지 않음 (연도별 헤더 구성이
    달라서 있는 컬럼만 채우는 방식).
    """
    enc = _detect_encoding(path)
    with open(path, encoding=enc) as f:
        header_lines = [f.readline() for _ in range(3)]
    lat = float(header_lines[1].split(":")[1].strip())
    lon = float(header_lines[2].split(":")[1].strip())

    df = pd.read_csv(path, sep="\t", skiprows=3, encoding=enc, engine="c", low_memory=False)

    dt_col = _find_column(df.columns, "관측시간")
    tide_col = _find_column(df.columns, "조위")
    wave_col = _find_column(df.columns, "유의파고")
    period_col = _find_column(df.columns, "유의파주기")
    max_wave_col = _find_column(df.columns, "최대파고")
    max_period_col = _find_column(df.columns, "최대파주기")

    out = pd.DataFrame()
    out["datetime"] = pd.to_datetime(df[dt_col], format="mixed", errors="coerce")
    if tide_col:
        out["tide_cm"] = pd.to_numeric(df[tide_col], errors="coerce")
    if wave_col:
        out["wave_height_m"] = pd.to_numeric(df[wave_col], errors="coerce")
    if period_col:
        out["wave_period_sec"] = pd.to_numeric(df[period_col], errors="coerce")
    if max_wave_col:
        out["max_wave_height_m"] = pd.to_numeric(df[max_wave_col], errors="coerce")
    if max_period_col:
        out["max_wave_period_sec"] = pd.to_numeric(df[max_period_col], errors="coerce")

    out["station_lat"] = lat
    out["station_lon"] = lon
    return out


def load_station_folder(folder: str, station_name: str) -> pd.DataFrame:
    """data/raw/{folder}의 모든 txt를 읽어서 합치고 station 컬럼을 붙임."""
    files = sorted(glob.glob(f"{folder}/*.txt"))
    frames = []
    for path in files:
        try:
            df = read_station_file(path)
        except Exception as e:
            print(f"  [스킵] {path}: {e}")
            continue
        frames.append(df)
    merged = pd.concat(frames, ignore_index=True)
    merged["station"] = station_name
    return merged
