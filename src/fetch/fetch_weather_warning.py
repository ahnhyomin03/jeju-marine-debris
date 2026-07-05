"""
기상청 기상특보 조회서비스 (data.go.kr)
https://www.data.go.kr/data/15000415/openapi.do

주의: BASE_URL은 Swagger 문서에서 흔히 쓰이는 패턴을 기준으로 추정한 값입니다.
실제 호출 결과 200이 아니거나 resultCode가 정상이 아니면, data.go.kr
상세페이지에서 정확한 엔드포인트를 다시 확인해야 합니다.

주의: 이 API의 발표시각(tmFc)은 YYYYMMDDHHmm 형식(분 단위)입니다.
해안쓰레기/해류 API의 날짜 필드(YYYYMMDD, 일 단위)와 자리수가 다르므로
나중에 날짜 기준으로 조인할 때 앞 8자리만 잘라 써야 합니다 (tmFc[:8]).
"""

import os
import requests
from dotenv import load_dotenv

load_dotenv()

BASE_URL = "http://apis.data.go.kr/1360000/WthrWrnInfoService/getWthrWrnList"

# Swagger 예제값 기준 추정. 실제 호출로 title에 "제주"가 포함되는지
# 검증 필요 (README/README 하단 주석 참고).
JEJU_STN_ID = "184"


def fetch_weather_warning(
    stn_id: str = JEJU_STN_ID,
    from_tm_fc: str = None,
    to_tm_fc: str = None,
    num_of_rows: int = 100,
    page_no: int = 1,
) -> list[dict]:
    """
    기상특보 발표 이력을 조회해서 dict 리스트로 반환.

    Args:
        stn_id: 지점코드. 기본값은 제주 추정 코드(184).
        from_tm_fc: 발표시각 조회 시작, YYYYMMDD.
        to_tm_fc: 발표시각 조회 끝, YYYYMMDD.
        num_of_rows: 한 페이지 결과 수.
        page_no: 페이지 번호.

    Returns:
        각 특보 건을 dict로 담은 리스트.
        (title, stnId, tmSeq, tmFc 포함. tmFc는 YYYYMMDDHHmm 형식)
    """
    service_key = os.getenv("KMA_WARNING_SERVICE_KEY")
    if not service_key:
        raise ValueError("KMA_WARNING_SERVICE_KEY가 .env에 설정되지 않았습니다.")

    params = {
        "ServiceKey": service_key,
        "pageNo": str(page_no),
        "numOfRows": str(num_of_rows),
        "dataType": "JSON",
        "stnId": stn_id,
    }
    if from_tm_fc:
        params["fromTmFc"] = from_tm_fc
    if to_tm_fc:
        params["toTmFc"] = to_tm_fc

    res = requests.get(BASE_URL, params=params, timeout=15)
    res.raise_for_status()

    body = res.json()["response"]
    result_code = body["header"]["resultCode"]
    if result_code != "00":
        raise RuntimeError(
            f"API 오류 (resultCode={result_code}): {body['header']['resultMsg']}"
        )

    items = body["body"].get("items")
    if not items:
        return []

    item_list = items["item"]
    if isinstance(item_list, dict):
        item_list = [item_list]

    records = []
    for item in item_list:
        records.append({
            "title": item.get("title"),
            "stnId": item.get("stnId"),
            "tmSeq": item.get("tmSeq"),
            "tmFc": item.get("tmFc"),  # YYYYMMDDHHmm - 다른 API의 날짜 필드와 자리수 다름
        })
    return records


if __name__ == "__main__":
    data = fetch_weather_warning(stn_id=JEJU_STN_ID)
    print(f"{len(data)}건 수집됨")
    for row in data[:3]:
        print(row)

    if data:
        jeju_matches = [r for r in data if r["title"] and "제주" in r["title"]]
        print(f"\nstnId={JEJU_STN_ID} 중 title에 '제주' 포함된 건: {len(jeju_matches)}/{len(data)}")
        if not jeju_matches:
            print("경고: stnId=184가 제주가 아닐 수 있습니다. 다른 지점코드 후보를 확인하세요.")
