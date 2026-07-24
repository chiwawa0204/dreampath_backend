# -*- coding: utf-8 -*-
"""
드림패스 (DreamPath) - Step③ 역량 격차 분석 & Step④ 복지/훈련 추천

Step③: 추천 직무의 필요역량 - 사용자 보유역량(추출된 키워드) = 부족 역량
Step④: 추천 직무 + 사용자 정보(지역 등) -> 훈련과정/복지혜택 추천
"""

import json
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def load_skill_requirements():
    with open(os.path.join(BASE_DIR, "skill_requirements.json"), encoding="utf-8") as f:
        return json.load(f)["job_skill_requirements"]


# =========================================================
# Step③: 역량 격차 분석
# =========================================================
def _loose_match(skill: str, user_keywords: list) -> bool:
    """대소문자 무시 + 부분 포함 관계로 느슨하게 매칭.
    예: 필요역량 '데이터베이스' vs 보유역량 'MySQL' 은 이 함수로는 못 잡음 -
    완전히 다른 표현(MySQL이 데이터베이스의 일종)까지 잡으려면 동의어 사전이나
    LLM 판단이 필요합니다 - 지금은 표면적 텍스트 유사도만 봅니다."""
    skill_low = skill.lower().replace(" ", "")
    for kw in user_keywords:
        kw_low = kw.lower().replace(" ", "")
        if skill_low in kw_low or kw_low in skill_low:
            return True
    return False


def analyze_skill_gap(job_title: str, user_keywords: list, skill_requirements: dict) -> dict:
    """추천 직무의 필요역량 중 사용자가 아직 안 보여준 역량을 부족 역량으로 반환."""
    required = skill_requirements.get(job_title)
    if required is None:
        return {
            "job_title": job_title,
            "status": "no_requirement_data",
            "message": f"'{job_title}'에 대한 필요역량 데이터가 아직 없습니다.",
            "have": [], "missing": [],
        }

    have = [s for s in required if _loose_match(s, user_keywords)]
    missing = [s for s in required if s not in have]

    return {
        "job_title": job_title,
        "status": "ok",
        "required_total": len(required),
        "have": have,
        "missing": missing,
        "readiness_ratio": round(len(have) / len(required), 2) if required else 0.0,
    }


# =========================================================
# Step④: 복지/훈련 추천
# =========================================================
def recommend_training(category_id: str, sample_data: dict, use_live_api: bool = True,
                        matched_unit_codes: list = None) -> dict:
    """직군에 맞는 훈련과정 추천.
    matched_unit_codes가 주어지면 그 능력단위와 정확히 연결된 과정을 우선 반환하고,
    없으면 같은 직군(category_id) 전체로 넓혀서 반환합니다 (기존 동작 유지).
    ⚠️ work24 실제 API(occupation 직종코드)와 우리 category_id 매핑표가 아직 없어서
    live 경로는 아직 못 씁니다 - 지금은 sample_data 기반으로만 동작."""
    if use_live_api:
        try:
            raise NotImplementedError(
                "work24 occupation 코드 <-> category_id 매핑표 미확보 - "
                "확보되면 fetch_hrdnet_training() 실제 호출로 교체 예정"
            )
        except Exception as e:
            source = "sample_fallback"
            reason = str(e)
    else:
        source = "sample_fallback"
        reason = "use_live_api=False"

    all_in_category = [c for c in sample_data["training_courses"] if c["category_id"] == category_id]

    if matched_unit_codes:
        exact = [c for c in all_in_category if c.get("unit_code") in matched_unit_codes]
        if exact:
            return {"source": source, "reason": reason, "courses": exact}

    return {"source": source, "reason": reason, "courses": all_in_category}


def recommend_welfare(region: str, sample_data: dict, use_live_api: bool = True) -> dict:
    """사용자 지역에 맞는 복지혜택 추천 (지역 일치 또는 '전국').

    실제 API 경로: fetch_subsidy_info() / fetch_youth_facility(ctpv_nm=..., sgg_nm=...)
    로 바로 대체 가능합니다 (지난 단계에서 확정된 함수)."""
    source = "sample_fallback"
    reason = None

    if use_live_api:
        try:
            import data_api_client as api
            if not api.get_data_go_kr_key():
                raise RuntimeError("DATA_GO_KR_KEY가 설정되지 않았습니다.")
            # 실제 호출 예시 (지역 문자열을 시도/시군구로 분리해서 넘겨야 함)
            # raw = api.fetch_subsidy_info()
            # 실제 파싱/필터링은 응답 구조 확인 후 구현
            raise NotImplementedError("실제 API 응답 필드 확인 후 파싱 로직 연결 예정")
        except Exception as e:
            reason = str(e)

    matched = [
        b for b in sample_data["welfare_benefits"]
        if b["region"] == region or b["region"] == "전국" or region in b["region"]
    ]
    return {"source": source, "reason": reason, "benefits": matched}


def recommend_support(job_title: str, category_id: str, region: str,
                       sample_data: dict, use_live_api: bool = True,
                       matched_unit_codes: list = None) -> dict:
    """Step④ 통합: 훈련과정 + 복지혜택 한번에 추천."""
    training = recommend_training(category_id, sample_data, use_live_api=use_live_api,
                                   matched_unit_codes=matched_unit_codes)
    welfare = recommend_welfare(region, sample_data, use_live_api=use_live_api)
    return {
        "job_title": job_title,
        "category_id": category_id,
        "region": region,
        "training": training,
        "welfare": welfare,
    }


# =========================================================
# Step①~④ 전체 통합 파이프라인
# =========================================================
def full_recommendation_pipeline(text: str, region: str, sample_data: dict, synonyms: dict,
                                  skill_requirements: dict, use_live_api: bool = True) -> dict:
    """문장+지역 입력 -> 직무추천 -> 역량격차분석 -> 복지/훈련추천까지 한번에."""
    import job_scoring as js

    step12 = js.recommend_jobs_from_text(text, sample_data, synonyms, use_live_api=use_live_api)
    if step12["status"] != "matched":
        return step12

    top_job = step12["ranked_jobs"][0]
    gap = analyze_skill_gap(top_job["job_title"], step12["extracted_keywords"], skill_requirements)
    support = recommend_support(
        top_job["job_title"], top_job["category_id"], region, sample_data,
        use_live_api=use_live_api, matched_unit_codes=top_job.get("matched_units"),
    )

    return {
        "status": "matched",
        "extraction_source": step12["extraction_source"],
        "extracted_keywords": step12["extracted_keywords"],
        "ranked_jobs": step12["ranked_jobs"],
        "skill_gap": gap,
        "support": support,
    }


if __name__ == "__main__":
    import matching_engine as me

    data, syn = me.load_data()
    skills = load_skill_requirements()

    print("=" * 60)
    print("[테스트] 카페 알바 경험 -> 전체 파이프라인")
    result = full_recommendation_pipeline(
        "알바하면서 재고 정리랑 포스기 계산을 했다",
        region="경기도 부천시",
        sample_data=data, synonyms=syn, skill_requirements=skills,
        use_live_api=False,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
