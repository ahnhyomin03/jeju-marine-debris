"""
해양수산부_국가 해안쓰레기 모니터링 정보 조회 서비스
https://www.data.go.kr/data/15114321/openapi.do

주의: 이 API는 메타데이터상 "실시간"으로 표기돼 있지만
실측 결과 2023년까지만 데이터가 존재함 (2024~2025 없음).
제주 지역은 4개 지점만 관측됨: 김녕리, 사계리, 차귀도, 위미
"""

import os
import re
import requests
from dotenv import load_dotenv

load_dotenv()

BASE_URL = (
    "https://apis.data.go.kr/1192000/service/"
    "NationOceanGarbageMonitoringInfoService/NationOceanGarbageMonitoringInfoService"
)


def fetch_coastal_debris(zone_name: str = None, num_of_rows: int = 200) -> list[dict]:
    """
    국가 해안쓰레기 모니터링 데이터를 조회해서 dict 리스트로 반환.

    Args:
        zone_name: 모니터링지역명 필터 (예: "제주"). None이면 전체 조회.
        num_of_rows: 가져올 최대 건수.

    Returns:
        각 관측 건을 dict로 담은 리스트.
    """
    service_key = os.getenv("COASTAL_DEBRIS_SERVICE_KEY")
    if not service_key:
        raise ValueError("COASTAL_DEBRIS_SERVICE_KEY가 .env에 설정되지 않았습니다.")

    params = {
        "serviceKey": service_key,
        "pageNo": "1",
        "numOfRows": str(num_of_rows),
    }
    if zone_name:
        params["monitoringZoneName"] = zone_name

    res = requests.get(BASE_URL, params=params, timeout=15)
    res.raise_for_status()

    items = re.findall(r"<item>(.*?)</item>", res.text, re.DOTALL)
    records = []
    for item in items:
        def get(tag):
            m = re.search(f"<{tag}>(.*?)</{tag}>", item)
            return m.group(1) if m else None

        records.append({
            "zone": get("monitoringzonename"),
            "year": get("monitoringyear"),
            "chasu": get("monitoringchasu"),
            "date": get("monitoringdate"),
            "people": get("monitoringpeoplenum"),
            "ea": get("monitoringea"),
            "kg": get("monitoringkg"),
            "l": get("monitoringl"),
        })
    return records


if __name__ == "__main__":
    data = fetch_coastal_debris(zone_name="제주")
    print(f"{len(data)}건 수집됨")
    for row in data[:3]:
        print(row)
