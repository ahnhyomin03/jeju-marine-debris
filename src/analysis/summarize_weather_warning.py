"""
제주 기상특보 발표 이력 기초 요약: 연도별/월별 발생 건수, 특보 종류별 분류.
실행: python -m src.analysis.summarize_weather_warning (프로젝트 루트에서)

주의: tmFc는 YYYYMMDDHHmm 형식(분 단위)이라 다른 API의 날짜 필드(YYYYMMDD)와
자리수가 다름. 연/월 추출 시 앞 4자리/6자리만 사용.
"""

import pandas as pd
from src.fetch.fetch_weather_warning import fetch_weather_warning

# title 텍스트에서 찾을 특보 종류 키워드. 순서대로 검사하며 먼저 매칭되는 것을 채택.
WARNING_TYPE_KEYWORDS = [
    "풍랑", "강풍", "폭풍해일", "태풍", "호우", "대설", "한파", "건조", "황사", "안개",
]


def classify_warning_type(title: str) -> str:
    """title 문자열에서 특보 종류 키워드를 찾아 반환. 매칭 없으면 '기타'."""
    if not title:
        return "기타"
    for keyword in WARNING_TYPE_KEYWORDS:
        if keyword in title:
            return keyword
    return "기타"


def summarize(stn_id: str = "184"):
    records = fetch_weather_warning(stn_id=stn_id)
    df = pd.DataFrame(records)

    df["year"] = df["tmFc"].str[:4]
    df["yearmonth"] = df["tmFc"].str[:6]
    df["warning_type"] = df["title"].apply(classify_warning_type)

    print("=== 연도별 발생 건수 ===")
    print(df["year"].value_counts().sort_index())

    print("\n=== 월별 발생 건수 (연-월) ===")
    print(df["yearmonth"].value_counts().sort_index())

    print("\n=== 특보 종류별 발생 건수 ===")
    print(df["warning_type"].value_counts())

    return df


if __name__ == "__main__":
    summarize()
