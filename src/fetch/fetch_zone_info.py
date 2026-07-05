"""
기상청 예보구역정보 조회서비스 (data.go.kr)
Base URL: http://apis.data.go.kr/1360000/FcstZoneInfoService/getFcstZoneCd

마스터데이터 성격의 API (자주 안 바뀜). 매번 호출하지 말고, 한 번 조회한
결과를 docs/jeju_marine_zones.md 에 정리해두고 그걸 참고하는 걸 권장.
(정리 스크립트: __main__ 블록 참고)
"""

import os
import requests
from dotenv import load_dotenv

load_dotenv()

BASE_URL = "http://apis.data.go.kr/1360000/FcstZoneInfoService/getFcstZoneCd"

# regSp(지역특성 코드) 중 해양 관련 6종
MARINE_REG_SP = {"H", "I", "J", "K", "L", "M"}


def fetch_all_zones(reg_id: str = None, num_of_rows: int = 2000, page_no: int = 1) -> list[dict]:
    """
    예보구역 목록을 조회해서 dict 리스트로 반환.

    Args:
        reg_id: 예보구역코드. None이면 전체 조회.
        num_of_rows: 한 페이지 결과 수 (전체 구역 수가 많지 않으므로 넉넉하게 지정).
        page_no: 페이지 번호.

    Returns:
        각 구역을 dict로 담은 리스트.
        (regId, regName, regEn, regSp, tmSt, tmEd, lat, lon, ht, regUp, stnWn, stnF3 포함)
    """
    service_key = os.getenv("KMA_ZONE_SERVICE_KEY")
    if not service_key:
        raise ValueError("KMA_ZONE_SERVICE_KEY가 .env에 설정되지 않았습니다.")

    params = {
        "ServiceKey": service_key,
        "pageNo": str(page_no),
        "numOfRows": str(num_of_rows),
        "dataType": "JSON",
    }
    if reg_id:
        params["regId"] = reg_id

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
            "regName": item.get("regName"),
            "regEn": item.get("regEn"),
            "regSp": item.get("regSp"),
            "tmSt": item.get("tmSt"),
            "tmEd": item.get("tmEd"),
            "lat": item.get("lat"),
            "lon": item.get("lon"),
            "ht": item.get("ht"),
            "regUp": item.get("regUp"),
            "stnWn": item.get("stnWn"),
            "stnF3": item.get("stnF3"),
        })
    return records


def filter_marine_zones(records: list[dict]) -> list[dict]:
    """regSp가 해양 관련 6종(H/I/J/K/L/M)인 것만 필터링."""
    return [r for r in records if r["regSp"] in MARINE_REG_SP]


def explore_jeju_reg_up(records: list[dict]) -> set:
    """
    regName에 "제주"가 포함된 행을 찾아 그 regUp 값들을 출력.
    제주 상위구역코드가 뭔지 모를 때 먼저 실행해서 확인하는 탐색용 함수.
    """
    jeju_rows = [r for r in records if r["regName"] and "제주" in r["regName"]]
    reg_up_codes = {r["regUp"] for r in jeju_rows if r["regUp"]}

    print(f"regName에 '제주' 포함된 행: {len(jeju_rows)}건")
    for r in jeju_rows:
        print(f"  regId={r['regId']} regName={r['regName']} regSp={r['regSp']} regUp={r['regUp']}")
    print(f"\n발견된 regUp 후보: {reg_up_codes}")

    return reg_up_codes


def filter_by_reg_up(records: list[dict], reg_up_codes: set) -> list[dict]:
    """
    regUp(상위구역코드)이 주어진 코드 집합에 속하는 행만 필터링.

    주의: 실제 데이터로 검증한 결과 이 방식은 부정확함.
    regUp은 "남해서부(12B10000)", "서해중부(12A20000)" 같은 광역 상위구역이라
    제주와 무관한 항로/구역(예: 여수-거문도, 완도-초도, 대천-어청도)도
    같은 regUp을 공유해서 오탐이 다수 발생함 (실측 21건).
    반대로 일부 항로(목포-제주, 완도-제주)는 regUp이 빈 문자열이라 누락됨 (2건).
    → 제주 관련 여부 판단은 get_jeju_marine_zones()의 regName 직접매칭 방식을 쓸 것.
    이 함수는 참고/탐색용으로만 남겨둠.
    """
    return [r for r in records if r["regUp"] in reg_up_codes]


def get_jeju_marine_zones(records: list[dict]) -> list[dict]:
    """
    regName에 "제주"가 직접 포함되고 regSp가 해양 6종인 행만 필터링.
    (filter_by_reg_up의 부정확성 때문에 이 방식을 최종 기준으로 채택)
    """
    return [
        r for r in records
        if r["regName"] and "제주" in r["regName"] and r["regSp"] in MARINE_REG_SP
    ]


if __name__ == "__main__":
    all_zones = fetch_all_zones()
    print(f"전체 구역: {len(all_zones)}건")

    marine_zones = filter_marine_zones(all_zones)
    print(f"해양 관련 구역(H/I/J/K/L/M): {len(marine_zones)}건")

    # 1단계: 제주 상위구역코드가 뭔지 모르므로 regName 기준으로 먼저 탐색
    jeju_reg_up = explore_jeju_reg_up(all_zones)

    # 2단계(참고용): regUp 방식은 부정확함이 확인됨 (filter_by_reg_up 주석 참고).
    # 최종 판단은 regName 직접매칭 방식(get_jeju_marine_zones)을 사용.
    jeju_marine_zones = get_jeju_marine_zones(all_zones)
    print(f"\n제주 관련 해양 세분구역 (regName 직접매칭 기준): {len(jeju_marine_zones)}건")
    for r in jeju_marine_zones:
        print(r)

    # 기상특보 API(stnId=184)와 코드 체계가 같은지 확인
    stn_184_matches = [r for r in all_zones if r["regId"] == "184"]
    print(f"\nregId='184'로 존재하는 행: {len(stn_184_matches)}건")
    if stn_184_matches:
        print("  ->", stn_184_matches[0])
    else:
        print("  -> stnId(특보 지점코드)와 regId(예보구역코드)는 다른 체계로 보임.")
