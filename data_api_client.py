# -*- coding: utf-8 -*-
"""
드림패스 (DreamPath) - 공공데이터 API 연동 클라이언트 (v2, 실제 문서 기준)

주의:
- 실제 서비스 키는 절대 코드에 하드코딩하지 않습니다.
  Colab: from google.colab import userdata; API_KEY = userdata.get('DATA_GO_KR_KEY')
  로컬:  환경변수 DATA_GO_KR_KEY / WORK24_KEY 로 관리
- 이 파일은 sandbox 환경 네트워크 제약으로 실제 호출 테스트는 못했습니다.
  Colab 등 실제 인터넷 접근 가능한 환경에서 실행/검증이 필요합니다.
- 아래 파라미터명은 실제 공공데이터포털 상세페이지 스크린샷을 보고 그대로 옮긴 것입니다
  (hrdkapi/Q-Net/청소년복지시설/보조금24/work24는 확인됨. odcloud만 Swagger 화면 기준 best-effort).

주의 - 인증키(serviceKey) 대소문자가 API마다 다릅니다!
  - hrdkapi(NCS001~007), 청소년복지시설  -> "serviceKey" (소문자)
  - Q-Net NCS 관련정보, 보조금24         -> "ServiceKey" (대문자 S)
  - work24 훈련과정                      -> "authKey"
"""

import os
import json
import xml.etree.ElementTree as ET

try:
    import requests
except ImportError:
    requests = None  # requirements: pip install requests

def get_data_go_kr_key() -> str:
    """호출 시점마다 환경변수를 새로 읽습니다.
    (모듈 import 시점에 값을 고정시키면, import 이후 키를 등록해도 반영이 안 되는
    문제가 있어서 이렇게 바꿨습니다.)
    .strip()으로 앞뒤 공백/줄바꿈을 제거합니다 - Colab Secrets에 복붙할 때
    의도치 않게 공백이 같이 들어가서 인증이 깨지는 경우가 흔합니다."""
    return os.environ.get("DATA_GO_KR_KEY", "").strip()


def get_work24_key() -> str:
    return os.environ.get("WORK24_KEY", "").strip()


def get_youth_policy_key() -> str:
    """온통청년(youthcenter.go.kr) 청년정책API 전용 키."""
    return os.environ.get("YOUTH_POLICY_KEY", "").strip()

HRDKAPI_BASE = "https://apis.data.go.kr/B490007/hrdkapi"

ENDPOINTS = {
    "ncs_large_category": f"{HRDKAPI_BASE}/NCS001",        # NCS 대분류 코드 조회
    "ncs_medium_category": f"{HRDKAPI_BASE}/NCS002",       # NCS 중분류 코드 조회
    "ncs_small_category": f"{HRDKAPI_BASE}/NCS003",        # NCS 소분류 코드 조회
    "ncs_job_category": f"{HRDKAPI_BASE}/NCS004",          # NCS 세분류(직무) 코드 조회
    "ncs_unit_category": f"{HRDKAPI_BASE}/NCS005",         # NCS 능력단위분류코드 조회
    "ncs_unit_elements": f"{HRDKAPI_BASE}/NCS006",         # NCS 능력단위요소 조회
    "ncs_keyword_search": f"{HRDKAPI_BASE}/NCS007",        # NCS 능력단위키워드 검색 (★ 매칭엔진 핵심)

    "ncs_qnet_info": "https://c.q-net.or.kr/openapi/Ncs1info/ncsinfo.do",

    "youth_facility": "https://apis.data.go.kr/1383000/yhis/YouthLvgFcltPoiService/getYouthLvgFcltPoiList",

    "subsidy24": "https://apis.data.go.kr/1741000/Subsidy24/getSubsidy24",

    "hrdnet_training": "https://www.work24.go.kr/cm/openApi/call/hr/callOpenApiSvcInfo310L01.do",

    # Swagger 화면만 확인됨 (요청변수 표 미확인) - best-effort, 실제 호출 전 검증 필요
    "ncs_odcloud_cert": "https://api.odcloud.kr/api/15157045/v1/uddi:435060ac-a8e4-4f8e-9ba8-e439686e90b6_20251231",

    # 한국사회보장정보원_복지서비스정보 (odcloud) - 실제 서비스명/요약/URL 제공, 금액·자격조건은 없음
    "welfare_service_info": "https://api.odcloud.kr/api/15083323/v1/uddi:3929b807-3420-44d7-a851-cc741fce65a1",

    # 온통청년 청년정책API - 학력/취업상태/특화조건별 필터링 가능, 별도 인증키 체계
    "youth_policy": "https://www.youthcenter.go.kr/go/ythip/getPlcy",
}


class DreamPathAPIError(Exception):
    pass


_DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
}


def _get(endpoint_key: str, params: dict, timeout: int = 25):
    url = ENDPOINTS.get(endpoint_key)
    if not url:
        raise DreamPathAPIError(f"'{endpoint_key}' 엔드포인트가 설정되지 않았습니다.")
    if requests is None:
        raise DreamPathAPIError("requests 패키지가 필요합니다: pip install requests")

    # 일부 공공 API가 User-Agent 없는 요청(파이썬 기본값)을 차단하는 경우가 있어
    # 브라우저처럼 보이는 헤더를 기본으로 넣습니다.
    resp = requests.get(url, params=params, headers=_DEFAULT_HEADERS, timeout=timeout)
    resp.raise_for_status()
    return _parse_response(resp)


def _parse_response(resp):
    content_type = resp.headers.get("Content-Type", "")
    text = resp.text
    if "json" in content_type or text.strip().startswith("{"):
        return json.loads(text)
    return ET.fromstring(text)


# =========================================================
# NCS (한국산업인력공단 hrdkapi) - 분류체계 조회 7종
# =========================================================

def fetch_ncs_large_category(degr: int = 22, usg_yn: str = "N", page: int = 1, num_rows: int = 10):
    """NCS 대분류 코드 조회 (NCS001)"""
    params = {
        "serviceKey": get_data_go_kr_key(),
        "pageNo": page,
        "numOfRows": num_rows,
        "USG_YN": usg_yn,
        "NCS_DEGR": degr,
    }
    return _get("ncs_large_category", params)


def fetch_ncs_medium_category(lclas_cd: str, degr: int = 22, usg_yn: str = "N",
                               page: int = 1, num_rows: int = 10):
    """NCS 중분류 코드 조회 (NCS002)"""
    params = {
        "serviceKey": get_data_go_kr_key(),
        "pageNo": page,
        "numOfRows": num_rows,
        "USG_YN": usg_yn,
        "NCS_DEGR": degr,
        "NCS_LCLAS_CD": lclas_cd,
    }
    return _get("ncs_medium_category", params)


def fetch_ncs_small_category(lclas_cd: str, mclas_cd: str, degr: int = 22, usg_yn: str = "N",
                              page: int = 1, num_rows: int = 10):
    """NCS 소분류 코드 조회 (NCS003)"""
    params = {
        "serviceKey": get_data_go_kr_key(),
        "pageNo": page,
        "numOfRows": num_rows,
        "USG_YN": usg_yn,
        "NCS_DEGR": degr,
        "NCS_LCLAS_CD": lclas_cd,
        "NCS_MCLAS_CD": mclas_cd,
    }
    return _get("ncs_small_category", params)


def fetch_ncs_job_category(lclas_cd: str, mclas_cd: str, sclas_cd: str, subd_cd: str = None,
                            degr: int = 22, page: int = 1, num_rows: int = 20):
    """NCS 세분류(직무) 코드 조회 (NCS004).

    ⚠️ subd_cd를 선택적으로 바꿨습니다 - 원래 세분류 '목록'을 조회하는 API인데
    세분류 코드를 미리 알아야 한다는 건 앞뒤가 안 맞아서, lclas+mclas+sclas
    까지만 넣고 호출해보는 걸 기본으로 합니다. 만약 서버가 subd_cd 없이는
    안 된다고 하면 그때 다시 필수로 되돌리면 됩니다."""
    params = {
        "serviceKey": get_data_go_kr_key(),
        "pageNo": page,
        "numOfRows": num_rows,
        "NCS_DEGR": degr,
        "NCS_LCLAS_CD": lclas_cd,
        "NCS_MCLAS_CD": mclas_cd,
        "NCS_SCLAS_CD": sclas_cd,
    }
    if subd_cd is not None:
        params["NCS_SUBD_CD"] = subd_cd
    return _get("ncs_job_category", params)


def fetch_ncs_unit_category(lclas_cd: str, mclas_cd: str, sclas_cd: str, subd_cd: str,
                            degr: int = 22, page: int = 1, num_rows: int = 10):
    """NCS 능력단위분류코드 조회 (NCS005)"""
    params = {
        "serviceKey": get_data_go_kr_key(),
        "pageNo": page,
        "numOfRows": num_rows,
        "NCS_DEGR": degr,
        "NCS_LCLAS_CD": lclas_cd,
        "NCS_MCLAS_CD": mclas_cd,
        "NCS_SCLAS_CD": sclas_cd,
        "NCS_SUBD_CD": subd_cd,
    }
    return _get("ncs_unit_category", params)


def fetch_ncs_unit_elements(cl_cd: str, compe_unit_factr_no: int = None,
                             degr: int = 22, page: int = 1, num_rows: int = 10):
    """NCS 능력단위요소 조회 (NCS006).
    cl_cd 예시: '0101010101_17v2' (NCS_CL_CD, 분류코드)"""
    params = {
        "serviceKey": get_data_go_kr_key(),
        "pageNo": page,
        "numOfRows": num_rows,
        "NCS_DEGR": degr,
        "NCS_CL_CD": cl_cd,
    }
    if compe_unit_factr_no is not None:
        params["COMPE_UNIT_FACTR_NO"] = compe_unit_factr_no
    return _get("ncs_unit_elements", params)


def fetch_ncs_keyword_search(keyword: str, lvl: int = 2, snum: int = 1, enum: int = 10,
                              page: int = 1, num_rows: int = 10):
    """★ NCS 능력단위키워드 검색 (NCS007) - 매칭엔진 핵심 API.

    자유 키워드(예: '마케팅', '바리스타')로 NCS 능력단위를 직접 검색할 수 있어서,
    분류코드를 단계별로 타고 내려가지 않아도 됩니다.

    lvl (검색대상영역): ✅ 2가 정상 동작 확인됨 (2026-07-23 브라우저 테스트,
        SWRD='바리스타'로 검색 시 resultCode 00 + 실제 데이터 응답 확인).
        1은 NODATA_ERROR 발생. 다른 값의 의미는 아직 불명확.
    snum/enum: 리턴 시작/종료 레코드번호 (페이지네이션과 유사)
    """
    params = {
        "serviceKey": get_data_go_kr_key(),
        "pageNo": page,
        "numOfRows": num_rows,
        "LVL": lvl,
        "SWRD": keyword,
        "SNUM": snum,
        "ENUM": enum,
    }
    return _get("ncs_keyword_search", params)


# =========================================================
# NCS 관련정보 서비스 (Q-Net)
# =========================================================
def fetch_qnet_ncs_info(page: int = 1, num_rows: int = 10, type_: str = "json"):
    """NCS 관련 정보 서비스 (Q-Net). ServiceKey는 대문자 S 주의."""
    params = {
        "type": type_,
        "pageNo": page,
        "numOfRows": num_rows,
        "ServiceKey": get_data_go_kr_key(),
    }
    return _get("ncs_qnet_info", params)


# =========================================================
# 청소년 복지시설 위치정보 (성평등가족부)
# =========================================================
def fetch_youth_facility(fclt_nm: str = None, ctpv_nm: str = None, sgg_nm: str = None,
                          page: int = 1, num_rows: int = 10, type_: str = "xml"):
    """청소년 복지시설(꿈드림 등) 위치정보 조회.
    fclt_nm: 시설명, ctpv_nm: 시도명(예: 서울특별시), sgg_nm: 시군구명(예: 종로구)"""
    params = {
        "serviceKey": get_data_go_kr_key(),
        "pageNo": page,
        "numOfRows": num_rows,
        "type": type_,
    }
    if fclt_nm:
        params["fcltNm"] = fclt_nm
    if ctpv_nm:
        params["ctpvNm"] = ctpv_nm
    if sgg_nm:
        params["sggNm"] = sgg_nm
    return _get("youth_facility", params)


# =========================================================
# 보조금24 (행정안전부)
# =========================================================
def fetch_subsidy_info(page: int = 1, num_rows: int = 20):
    """정부/지자체 지원사업(보조금24) 통계 정보 조회. ServiceKey 대문자 S 주의.
    ⚠️ 검색어 파라미터 없음 - 페이지 단위로 가져온 후 우리 쪽에서 필터링."""
    params = {
        "ServiceKey": get_data_go_kr_key(),
        "pageNo": page,
        "numOfRows": num_rows,
    }
    return _get("subsidy24", params)


# =========================================================
# 국민내일배움카드 훈련과정 (고용24/work24)
# =========================================================
def fetch_hrdnet_training(srch_tra_st_dt: str, srch_tra_end_dt: str,
                           tra_area1: str = None, page_num: int = 1, page_size: int = 20,
                           sort: str = "ASC", sort_col: int = 2):
    """국민내일배움카드 훈련과정 조회.
    ✅ 실제 API 문서로 재확인된 정확한 엔드포인트/파라미터 (이전 버전은 완전히
    다른 API(채용정보)였음 - 브라우저 테스트로 확인).

    srch_tra_st_dt / srch_tra_end_dt: 훈련시작/종료일자, 'YYYYMMDD' 형식 (필수!)
        예: '20260101', '20261231'
    tra_area1: 훈련지역 대분류 코드 (선택, 문서 예제엔 대괄호 안 값 - 실제 코드값은
        별도 코드표 확인 필요)
    """
    params = {
        "authKey": get_work24_key(),
        "returnType": "XML",
        "outType": 1,
        "pageNum": page_num,
        "pageSize": page_size,
        "srchTraStDt": srch_tra_st_dt,
        "srchTraEndDt": srch_tra_end_dt,
        "sort": sort,
        "sortCol": sort_col,
    }
    if tra_area1:
        params["srchTraArea1"] = tra_area1
    return _get("hrdnet_training", params)


# =========================================================
# NCS능력단위별 자격종목조회 (odcloud) - best-effort, 요청변수 표 미확인
# =========================================================
def fetch_ncs_odcloud_cert(page: int = 1, per_page: int = 10):
    """⚠️ odcloud 표준 패턴(serviceKey/page/perPage)으로 추정 구현했습니다.
    실제 요청변수 표를 못 봐서, Colab에서 먼저 테스트 후 에러 나면 파라미터명
    조정이 필요할 수 있습니다."""
    params = {
        "serviceKey": get_data_go_kr_key(),
        "page": page,
        "perPage": per_page,
    }
    return _get("ncs_odcloud_cert", params)


def fetch_welfare_service_info(page: int = 1, per_page: int = 100, return_type: str = "JSON"):
    """한국사회보장정보원_복지서비스정보 조회.
    ✅ 실제 확인된 파라미터: page, perPage, returnType (Swagger 문서로 확인됨).
    응답 필드: 서비스아이디, 서비스명, 서비스URL, 서비스요약, 사이트, 대표문의,
    소관부처명, 소관조직명, 기준연도, 최종수정일.
    ⚠️ 금액/자격조건 전용 필드는 없음 - '서비스요약' 텍스트에 일부 포함될 수 있음."""
    params = {
        "serviceKey": get_data_go_kr_key(),
        "page": page,
        "perPage": per_page,
        "returnType": return_type,
    }
    return _get("welfare_service_info", params)


# =========================================================
# 온통청년 청년정책API (youthcenter.go.kr)
# =========================================================
def fetch_youth_policy(
    page_num: int = 1, page_size: int = 100, page_type: str = "1",
    plcy_kywd_nm: str = None, plcy_nm: str = None, zip_cd: str = None,
    lclsf_nm: str = None, mclsf_nm: str = None, rtn_type: str = "json",
):
    """온통청년 청년정책 목록 조회.
    ✅ 실제 확인된 요청 파라미터 (2026-07-24 문서 확인):
    apiKeyNm(필수), pageNum, pageSize, pageType(1=목록/2=상세), plcyNo,
    rtnType(xml/json), plcyKywdNm(키워드1,키워드2), plcyExplnCn, plcyNm,
    zipCd(법정시군구코드 5자리), lclsfNm(정책대분류), mclsfNm(정책중분류).

    정책대분류(lclsfNm) 예시: 일자리/주거/교육/복지문화/참여권리
    정책중분류(mclsfNm) 예시: 취업/주택 및 거주지/전월세 및 주거급여 지원/
        미래역량강화/교육비지원/취약계층 및 금융지원 등
    (전체 코드는 API코드정보.xlsx 참고 - 별도 보관)

    ⚠️ 학력요건(schoolCd)/취업상태(jobCd)/특화조건(sbizCd) 등이 요청 파라미터로
    직접 필터 가능한지는 이 문서 화면에서 안 보여서 미확인 - 응답 필드에서
    확인 후 클라이언트 사이드 필터링으로 우선 처리."""
    params = {
        "apiKeyNm": get_youth_policy_key(),
        "pageNum": page_num,
        "pageSize": page_size,
        "pageType": page_type,
        "rtnType": rtn_type,
    }
    if plcy_kywd_nm:
        params["plcyKywdNm"] = plcy_kywd_nm
    if plcy_nm:
        params["plcyNm"] = plcy_nm
    if zip_cd:
        params["zipCd"] = zip_cd
    if lclsf_nm:
        params["lclsfNm"] = lclsf_nm
    if mclsf_nm:
        params["mclsfNm"] = mclsf_nm
    return _get("youth_policy", params)


# =========================================================
# 오프라인 안전장치: 실제 API 실패 시 샘플 데이터로 폴백
# =========================================================
def get_ncs_data_safe(keyword: str, sample_data: dict) -> dict:
    """NCS007 키워드검색을 우선 시도하고, 실패하면 샘플 데이터로 폴백."""
    try:
        if not get_data_go_kr_key():
            raise DreamPathAPIError("DATA_GO_KR_KEY가 설정되지 않았습니다.")
        return {"source": "live_api", "data": fetch_ncs_keyword_search(keyword)}
    except Exception as e:
        matched = [
            u for u in sample_data["ncs_competency_units"]
            if keyword in u["unit_name"] or keyword in (u.get("job_title") or "")
        ]
        return {"source": "sample_fallback", "reason": str(e), "data": matched}


if __name__ == "__main__":
    with open(os.path.join(os.path.dirname(__file__), "sample_data.json"), encoding="utf-8") as f:
        sample = json.load(f)

    result = get_ncs_data_safe("바리스타", sample)
    print(json.dumps(result, ensure_ascii=False, indent=2))
