"""
국립해양조사원 바다누리 해양정보서비스 (khoa.go.kr) - 해류/조류 데이터 수집

주의: 이건 data.go.kr과 별개의 인증 시스템입니다.
https://www.khoa.go.kr/oceangrid/ 에서 별도 회원가입 + API 키 발급 필요.

아래 코드는 공식 문서에서 확인된 요청 패턴을 뼈대로 작성한 것으로,
관측소 코드(ObsCode)와 실제 응답 필드는 가입 후 직접 확인해서
채워 넣어야 합니다. (제주 인근 관측소가 있는지부터 확인 필수)
"""

import os
import requests
from dotenv import load_dotenv

load_dotenv()

BASE_URL = "http://www.khoa.go.kr/api/oceangrid/fcTidalCurrent/search.do"


def fetch_tidal_current(obs_code: str, date: str) -> dict:
    """
    조류예보 데이터를 조회.

    Args:
        obs_code: 관측(예보)소 코드. khoa.go.kr에서 "관측소 목록"으로 확인.
        date: 검색 기준 날짜, YYYYMMDD 형식.

    Returns:
        API 응답 JSON (dict).
    """
    service_key = os.getenv("KHOA_SERVICE_KEY")
    if not service_key:
        raise ValueError("KHOA_SERVICE_KEY가 .env에 설정되지 않았습니다.")

    params = {
        "ServiceKey": service_key,
        "ObsCode": obs_code,
        "Date": date,
        "ResultType": "json",
    }
    res = requests.get(BASE_URL, params=params, timeout=15)
    res.raise_for_status()
    return res.json()


if __name__ == "__main__":
    # TODO: 제주 인근 실제 관측소 코드로 교체해서 테스트
    result = fetch_tidal_current(obs_code="16LTC13", date="20180213")
    print(result)
