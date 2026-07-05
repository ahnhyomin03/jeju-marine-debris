"""
국가해양관측망 실측 파랑 (data.go.kr)
Base URL: http://apis.data.go.kr/1192136/noonWave/GetNoonWaveApiService

주의: reqDate로 과거 조회가 어디까지 되는지 실측 검증한 결과
(docs/noon_wave_notes.md 참고):
- 2025-01-01 이전은 NODATA_ERROR (resultCode=03) — 완전히 조회 불가.
- 2025-01-01 이후라도 관측소별로 특정 날짜에 파고/파주기/파향/최대파고/
  최대파주기 값이 전부 0.0으로 나오는 경우가 있음. 이건 실측값이 아니라
  결측(장비 점검 등) placeholder로 보임 — 그대로 신뢰하면 안 되고
  is_all_zero() 같은 체크로 걸러야 함.
- 따라서 국가 해안쓰레기 모니터링 데이터(2008~2023)와는 시기가 안 겹쳐서
  과거 조인은 불가능. 2025-01-01 이후 실시간/최근 데이터 축적용으로만 사용.
"""

import os
import requests
from dotenv import load_dotenv

load_dotenv()

BASE_URL = "http://apis.data.go.kr/1192136/noonWave/GetNoonWaveApiService"

# 브라우저 개발자도구로 확인한 관측소 코드 (data.go.kr select 드롭다운 value)
JEJU_NOON_WAVE_STATIONS = {
    "제주남부": "KG_0021",
    "제주해협": "KG_0028",
    "중문해수욕장": "TW_0075",
}


def is_all_zero(record: dict) -> bool:
    """파고/파주기/파향/최대파고/최대파주기가 전부 0이면 결측 placeholder로 간주."""
    fields = ["wvhgt", "wvpd", "wvdrct", "maxWvhgt", "maxWvpd"]
    return all(record.get(f) == 0 for f in fields)


def fetch_noon_wave(
    obs_code: str,
    req_date: str = None,
    num_of_rows: int = 10,
    page_no: int = 1,
    min_interval: int = None,
) -> list[dict]:
    """
    관측소별 실측 파랑 데이터를 조회해서 dict 리스트로 반환.

    Args:
        obs_code: 관측소 코드 (예: "KG_0021"). JEJU_NOON_WAVE_STATIONS 참고.
        req_date: 요청일자 YYYYMMDD. None이면 API 기본값(당일) 사용.
        num_of_rows: 한 페이지 결과 수 (최댓값 300).
        page_no: 페이지 번호.
        min_interval: 시간 간격(분), 기본값 1, 최댓값 60.

    Returns:
        각 관측 시각을 dict로 담은 리스트.
        (obsvtrNm, lot, lat, obsrvnDt, wvhgt, wvpd, wvdrct, maxWvhgt, maxWvpd 포함)

    Raises:
        RuntimeError: resultCode가 정상(00)이 아닌 경우
        (03=데이터 없음, 10=잘못된 파라미터, 11=필수 파라미터 없음 등).
    """
    service_key = os.getenv("KMA_NOONWAVE_SERVICE_KEY")
    if not service_key:
        raise ValueError("KMA_NOONWAVE_SERVICE_KEY가 .env에 설정되지 않았습니다.")

    params = {
        "serviceKey": service_key,
        "type": "json",
        "obsCode": obs_code,
        "numOfRows": str(num_of_rows),
        "pageNo": str(page_no),
    }
    if req_date:
        params["reqDate"] = req_date
    if min_interval:
        params["min"] = str(min_interval)

    res = requests.get(BASE_URL, params=params, timeout=15)
    res.raise_for_status()

    body = res.json()
    result_code = body["header"]["resultCode"]
    if result_code != "00":
        raise RuntimeError(
            f"API 오류 (resultCode={result_code}): {body['header']['resultMsg']}"
        )

    item_list = body["body"]["items"]["item"]
    if isinstance(item_list, dict):
        item_list = [item_list]

    records = []
    for item in item_list:
        records.append({
            "obsvtrNm": item.get("obsvtrNm"),
            "lot": item.get("lot"),
            "lat": item.get("lat"),
            "obsrvnDt": item.get("obsrvnDt"),
            "wvhgt": item.get("wvhgt"),
            "wvpd": item.get("wvpd"),
            "wvdrct": item.get("wvdrct"),
            "maxWvhgt": item.get("maxWvhgt"),
            "maxWvpd": item.get("maxWvpd"),
        })
    return records


def fetch_noon_wave_by_name(station_name: str, **kwargs) -> list[dict]:
    """관측소명("제주남부" 등)으로 조회. JEJU_NOON_WAVE_STATIONS에 등록된 이름만 지원."""
    obs_code = JEJU_NOON_WAVE_STATIONS.get(station_name)
    if not obs_code:
        raise ValueError(
            f"'{station_name}'은 등록된 관측소명이 아닙니다. "
            f"사용 가능: {list(JEJU_NOON_WAVE_STATIONS.keys())}"
        )
    return fetch_noon_wave(obs_code, **kwargs)


if __name__ == "__main__":
    for name in JEJU_NOON_WAVE_STATIONS:
        print(f"=== {name} ({JEJU_NOON_WAVE_STATIONS[name]}) ===")
        try:
            data = fetch_noon_wave_by_name(name, num_of_rows=3)
        except RuntimeError as e:
            print(f"  {e}")
            continue
        for row in data:
            flag = " [결측 placeholder 의심]" if is_all_zero(row) else ""
            print(f"  {row}{flag}")
        print()
