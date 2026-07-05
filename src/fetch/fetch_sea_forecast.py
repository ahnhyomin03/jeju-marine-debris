"""
기상청 단기예보 통보문 조회서비스 - 해상예보조회 (data.go.kr)
Base URL: http://apis.data.go.kr/1360000/VilageFcstMsgService/getSeaFcst

주의 (docs/sea_forecast_notes.md 참고): tmFc 파라미터는 실제로 무시됨.
과거 시점(예: 201802131100)이나 형식이 다른 값(YYYYMMDD)을 넣어도,
아예 값을 안 넣어도 전부 동일하게 "가장 최근 발표된 예보"만 반환됨.
→ 이 API로는 과거 시점 해상예보를 조회할 수 없음. 국가 해안쓰레기
모니터링 데이터(2008~2023)와 조인 불가능. 실시간/최신 예보 조회 용도로만 사용.
"""

import os
import requests
from dotenv import load_dotenv

load_dotenv()

BASE_URL = "http://apis.data.go.kr/1360000/VilageFcstMsgService/getSeaFcst"

# docs/jeju_marine_zones.md의 제주 해역 구역(H/I, regSp) 9건.
# 항로(M) 구역은 이 API의 대상이 아니라고 판단해 제외.
JEJU_SEA_REG_IDS = {
    "12B10300": "제주도앞바다",
    "12B10301": "제주도동부앞바다",
    "12B10302": "제주도북부앞바다",
    "12B10303": "제주도남부앞바다",
    "12B10304": "제주도서부앞바다",
    "12B10411": "제주도남서쪽안쪽먼바다",
    "12B10412": "제주도남동쪽안쪽먼바다",
    "12B10420": "제주도남쪽바깥먼바다",
    "12B10500": "제주도해상",
}


def fetch_sea_forecast(
    reg_id: str,
    tm_fc: str = None,
    num_of_rows: int = 20,
    page_no: int = 1,
) -> list[dict]:
    """
    해상예보구역별 최신 예보를 조회해서 dict 리스트로 반환.

    Args:
        reg_id: 예보구역코드. JEJU_SEA_REG_IDS 참고.
        tm_fc: 발표시각 YYYYMMDDHHmm. ⚠️ 실측 결과 이 값은 무시되고
            항상 최신 예보만 반환됨 (docs/sea_forecast_notes.md 참고).
            과거 조회 용도로 쓰지 말 것 — 함수 시그니처에는 문서 스펙대로
            남겨두되, 실제로는 조회 결과에 영향을 주지 않음.
        num_of_rows: 한 페이지 결과 수. 구역당 예보 시점이 9개 고정이라
            기본값 20이면 전부 받아옴.
        page_no: 페이지 번호.

    Returns:
        각 예보 시점(numEf)을 dict로 담은 리스트.
        (regId, tmFc, numEf, wd1/wd2/wdTnd, ws1/ws2, wh1/wh2, wf, wfCd, rnYn 포함)

    Raises:
        RuntimeError: resultCode가 정상(00)이 아닌 경우.
    """
    service_key = os.getenv("KMA_SEAFCST_SERVICE_KEY")
    if not service_key:
        raise ValueError("KMA_SEAFCST_SERVICE_KEY가 .env에 설정되지 않았습니다.")

    params = {
        "ServiceKey": service_key,
        "pageNo": str(page_no),
        "numOfRows": str(num_of_rows),
        "dataType": "JSON",
        "regId": reg_id,
    }
    if tm_fc:
        params["tmFc"] = tm_fc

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
            "regId": item.get("regId"),
            "tmFc": item.get("tmFc"),
            "numEf": item.get("numEf"),
            "wd1": item.get("wd1"),
            "wd2": item.get("wd2"),
            "wdTnd": item.get("wdTnd"),
            "ws1": item.get("ws1"),
            "ws2": item.get("ws2"),
            "wh1": item.get("wh1"),
            "wh2": item.get("wh2"),
            "wf": item.get("wf"),
            "wfCd": item.get("wfCd"),
            "rnYn": item.get("rnYn"),
        })
    return records


def fetch_all_jeju_sea_forecast(**kwargs) -> list[dict]:
    """
    JEJU_SEA_REG_IDS 9개 구역 전부를 조회해서 하나의 리스트로 합쳐 반환.
    특정 구역이 NO_DATA(resultCode=03)면 그 구역만 건너뜀
    (예: 12B10500 제주도해상은 항상 NO_DATA — sea_forecast_notes.md 참고).
    """
    records = []
    for reg_id in JEJU_SEA_REG_IDS:
        try:
            records.extend(fetch_sea_forecast(reg_id, **kwargs))
        except RuntimeError:
            continue
    return records


if __name__ == "__main__":
    print("=== 최신 예보(tmFc 없이) vs 과거 시점(tmFc=201802131100) 비교 ===")
    recent = fetch_sea_forecast("12B10300")
    historical = fetch_sea_forecast("12B10300", tm_fc="201802131100")
    print(f"최신 조회 tmFc: {recent[0]['tmFc']}")
    print(f"과거 조회(201802131100) 응답 tmFc: {historical[0]['tmFc']}")
    if recent[0]["tmFc"] == historical[0]["tmFc"]:
        print("→ tmFc 파라미터가 무시됨: 과거 시점 조회 불가능 (docs/sea_forecast_notes.md 참고)")
    print()

    print("=== 제주 해역 9개 구역 최신 예보 ===")
    for reg_id, reg_name in JEJU_SEA_REG_IDS.items():
        try:
            data = fetch_sea_forecast(reg_id, num_of_rows=1)
        except RuntimeError as e:
            print(f"{reg_id} ({reg_name}): {e}")
            continue
        print(f"{reg_id} ({reg_name}): {data[0]}")
