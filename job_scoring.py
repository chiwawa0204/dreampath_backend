# -*- coding: utf-8 -*-
"""
드림패스 (DreamPath) - Step②: 키워드 -> NCS 검색 -> 직무별 점수 계산

팀 설계도 흐름: 키워드 -> NCS 능력단위 검색 -> 직무-NCS 매핑 -> 직무별 점수 계산

이 파일이 matching_engine.py / llm_keyword_extractor.py (해석기)와
data_api_client.py (실제 데이터 조회)를 이어붙이는 "연결 파이프라인"입니다.

점수 계산 공식:
    직무 점수 = 그 직무에 매칭된 NCS 능력단위 hit 수의 합
    정규화 점수 = 직무 점수 / 최고 점수 직무의 점수  (0~1, 1위가 항상 1.0)

⚠️ 실제 NCS007 API 응답의 정확한 필드명은 아직 검증되지 않았습니다.
   _normalize_ncs007_response()가 여러 후보 필드명을 시도하도록 방어적으로
   짜여 있지만, 실제 응답을 받으면 이 함수만 고치면 전체 파이프라인이 정확해집니다.
"""

import os
import sys
import json

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import data_api_client as api
import matching_engine as me


# =========================================================
# NCS007 응답 정규화 (실제 필드명 미검증 - 후보 키로 방어적 추출)
# =========================================================
# ✅ 실제 확인된 필드명 (2026-07-23 브라우저 테스트, LVL=2 SWRD=바리스타)
# 우선순위 1순위가 실제 확인된 필드, 뒤는 혹시 몰라 남겨둔 대안 후보
_UNIT_CODE_KEYS = ["NCS_CL_CD", "ncsCd", "ncsCode", "clCd", "unitCode"]
_UNIT_NAME_KEYS = ["COMPE_UNIT_NAME", "ncsNm", "ncsName", "clNm", "unitNm", "unitName"]
_JOB_TITLE_KEYS = ["NCS_SUBD_CDNM", "jobNm", "dclasNm", "subdNm", "jobTitle", "sclasNm"]
_DESCRIPTION_KEYS = ["COMPE_UNIT_DEF", "ncsDc", "dtlDc", "description"]


def _first_match(d: dict, candidate_keys: list, default=None):
    for k in candidate_keys:
        if k in d and d[k]:
            return d[k]
    return default


def _extract_items(raw_response):
    """data.go.kr 계열 표준 응답 구조(response->body->items->item)를 우선 시도하고,
    안 맞으면 다른 흔한 형태도 시도.

    ✅ 실제 확인된 구조 (2026-07-23 브라우저 테스트):
       {"response": {"header": {"resultCode": "03", "resultMsg": "NODATA_ERROR"}}}
    resultCode가 "00"(정상)이 아니면 조회 결과가 없거나 에러인 것이므로 빈 리스트를 반환합니다."""
    if isinstance(raw_response, list):
        return raw_response
    if isinstance(raw_response, dict):
        result_code = raw_response.get("response", {}).get("header", {}).get("resultCode")
        if result_code is not None and result_code != "00":
            result_msg = raw_response.get("response", {}).get("header", {}).get("resultMsg", "")
            print(f"⚠️ NCS API 응답 코드 {result_code}: {result_msg} (검색 결과 없음 또는 파라미터 확인 필요)")
            return []
        try:
            items = raw_response["response"]["body"]["items"]["item"]
            return items if isinstance(items, list) else [items]
        except (KeyError, TypeError):
            pass
        # 흔한 대안 구조들
        for path in [("items",), ("data",), ("result", "items")]:
            node = raw_response
            try:
                for p in path:
                    node = node[p]
                if isinstance(node, list):
                    return node
                if isinstance(node, dict):
                    return [node]
            except (KeyError, TypeError):
                continue
    return []


def _normalize_ncs007_response(raw_response) -> list:
    """NCS007(키워드검색) 응답을 [{unit_code, unit_name, job_title, description}, ...] 형태로 정규화."""
    items = _extract_items(raw_response)
    normalized = []
    for item in items:
        if not isinstance(item, dict):
            continue
        normalized.append(
            {
                "unit_code": _first_match(item, _UNIT_CODE_KEYS, default="UNKNOWN"),
                "unit_name": _first_match(item, _UNIT_NAME_KEYS, default=""),
                "job_title": _first_match(item, _JOB_TITLE_KEYS, default=""),
                "description": _first_match(item, _DESCRIPTION_KEYS, default=""),
            }
        )
    return normalized


# =========================================================
# 키워드 하나당 NCS 유닛 검색 (실제 API 우선, 실패시 샘플데이터 폴백)
# =========================================================
def search_ncs_units_for_keyword(keyword: str, sample_data: dict, use_live_api: bool = True) -> list:
    if use_live_api and api.get_data_go_kr_key():
        try:
            raw = api.fetch_ncs_keyword_search(keyword)
            normalized = _normalize_ncs007_response(raw)
            if normalized:
                return normalized
        except Exception:
            pass  # 아래 폴백으로 진행

    # 폴백: sample_data.json 안에서 substring 매칭 (matching_engine과 동일한 방식)
    hits = []
    for u in sample_data["ncs_competency_units"]:
        haystack = " ".join([u["unit_name"], u.get("job_title") or "", " ".join(u.get("match_keywords", []))])
        if keyword in haystack:
            hits.append(
                {
                    "unit_code": u["unit_code"],
                    "unit_name": u["unit_name"],
                    "job_title": u.get("job_title", ""),
                    "category_id": u.get("category_id"),  # 샘플데이터는 카테고리 정보도 있음
                }
            )
    return hits


# =========================================================
# 직무별 점수 계산 (Step②의 핵심)
# =========================================================
def score_jobs_from_keywords(keywords: list, sample_data: dict, use_live_api: bool = True) -> list:
    """추출된 키워드 리스트를 받아 NCS 검색 -> 직무별 점수 집계 -> 순위 리스트 반환."""
    unit_hits = {}  # unit_code -> record

    for kw in keywords:
        units = search_ncs_units_for_keyword(kw, sample_data, use_live_api=use_live_api)
        for u in units:
            code = u["unit_code"]
            if code not in unit_hits:
                unit_hits[code] = {
                    "unit_code": code,
                    "unit_name": u.get("unit_name", ""),
                    "job_title": u.get("job_title") or "미상",
                    "category_id": u.get("category_id"),
                    "hit_count": 0,
                    "matched_keywords": [],
                }
            unit_hits[code]["hit_count"] += 1
            unit_hits[code]["matched_keywords"].append(kw)

    # 직무명 기준으로 재집계
    job_scores = {}
    for u in unit_hits.values():
        job = u["job_title"]
        if job not in job_scores:
            job_scores[job] = {
                "job_title": job,
                "category_id": u["category_id"],
                "raw_score": 0,
                "matched_units": [],
                "matched_keywords": set(),
            }
        job_scores[job]["raw_score"] += u["hit_count"]
        job_scores[job]["matched_units"].append(u["unit_code"])
        job_scores[job]["matched_keywords"].update(u["matched_keywords"])

    max_score = max((j["raw_score"] for j in job_scores.values()), default=0)

    ranked = []
    for job in job_scores.values():
        ranked.append(
            {
                "job_title": job["job_title"],
                "category_id": job["category_id"],
                "raw_score": job["raw_score"],
                "normalized_score": round(job["raw_score"] / max_score, 2) if max_score else 0.0,
                "matched_units": job["matched_units"],
                "matched_keywords": sorted(job["matched_keywords"]),
            }
        )
    ranked.sort(key=lambda x: -x["raw_score"])
    return ranked


# =========================================================
# 전체 파이프라인: 문장 -> (룰기반 or LLM) 키워드추출 -> 직무 순위
# =========================================================
def recommend_jobs_from_text(text: str, sample_data: dict, synonyms: dict, use_live_api: bool = True) -> dict:
    """Step①+②를 합친 전체 파이프라인.
    LLM 추출기가 설정돼 있으면 그걸 우선 쓰고, 아니면 룰 기반으로 폴백."""
    keywords = []
    extraction_source = None

    try:
        import llm_keyword_extractor as lke
        llm_result = lke.extract_keywords_llm(text)
        if llm_result.get("status") == "needs_followup":
            return {
                "status": "needs_followup",
                "clarification_question": llm_result.get("clarification_question"),
                "extraction_source": "llm",
            }
        keywords = llm_result.get("keywords", [])
        extraction_source = "llm"
    except Exception:
        rule_result = me.match_input(text, sample_data, synonyms)
        if rule_result["status"] in ("needs_followup", "no_match"):
            return {
                "status": rule_result["status"],
                "clarification_question": rule_result.get("followup_question")
                or rule_result.get("clarification_question"),
                "extraction_source": "rule_based",
            }
        # 룰 기반 결과에서는 matched_units의 matched_keywords를 키워드로 사용
        for unit in rule_result.get("matched_units", []):
            keywords.extend([m["keyword"] for m in unit["matched_keywords"]])
        keywords = list(set(keywords))
        extraction_source = "rule_based"

    if not keywords:
        return {"status": "no_match", "extraction_source": extraction_source}

    ranked_jobs = score_jobs_from_keywords(keywords, sample_data, use_live_api=use_live_api)

    return {
        "status": "matched",
        "extraction_source": extraction_source,
        "extracted_keywords": keywords,
        "ranked_jobs": ranked_jobs,
    }


if __name__ == "__main__":
    data, syn = me.load_data()

    print("=" * 60)
    print("[테스트 1] 기술 키워드 (LLM 없으면 룰 기반 폴백 -> 매칭 실패 예상)")
    result = recommend_jobs_from_text(
        "Python과 MySQL을 활용하여 웹 프로젝트를 진행했고 React를 이용해 쇼핑몰을 개발했습니다.",
        data, syn, use_live_api=False,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))

    print("=" * 60)
    print("[테스트 2] 생활 경험 키워드 (룰 기반으로 정상 매칭 -> NCS 검색 -> 직무 순위)")
    result2 = recommend_jobs_from_text(
        "알바하면서 재고 정리랑 포스기 계산을 했다", data, syn, use_live_api=False
    )
    print(json.dumps(result2, ensure_ascii=False, indent=2))
