# -*- coding: utf-8 -*-
"""
드림패스 (DreamPath) - 경험 → NCS 역량 매칭 엔진
핵심 요구사항 ②: 대화형 경험-역량 매칭 로직 (NCS 기반)

형태소 분석기(KoNLPy 등) 없이, 키워드 substring 매칭 + 동의어 사전으로
구어체/은어/축약 표현까지 커버하는 경량 룰 기반 접근.
"""

import json
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def load_data():
    with open(os.path.join(BASE_DIR, "sample_data.json"), encoding="utf-8") as f:
        data = json.load(f)
    with open(os.path.join(BASE_DIR, "synonyms.json"), encoding="utf-8") as f:
        syn = json.load(f)
    return data, syn


def _normalize(text: str) -> str:
    return text.replace(" ", "").strip()


def _keyword_hit(text_norm: str, keyword: str, groups: dict):
    """keyword 자신 또는 동의어 그룹의 변형 표현이 text에 포함되는지 확인.
    포함되면 실제 매칭된 표현(변형)을 반환, 아니면 None."""
    variants = groups.get(keyword, [keyword])
    for v in variants:
        if _normalize(v) in text_norm:
            return v
    return None


def match_input(raw_text: str, data: dict, syn: dict) -> dict:
    """사용자의 구어체 경험/관심사 입력 하나를 NCS 능력단위 및 직군에 매칭."""
    groups = syn["synonym_groups"]
    vague_markers = syn["vague_markers"]
    text_stripped = raw_text.strip()
    text_norm = _normalize(text_stripped)

    # --- 1. 입력 부족·모호 입력 처리 ---
    if len(text_norm) < 2 or any(_normalize(m) in text_norm for m in vague_markers):
        return {
            "status": "needs_followup",
            "reason": "input_too_short_or_vague",
            "followup_question": (
                "구체적인 경험이 바로 안 떠올라도 괜찮아요! "
                "예를 들어 '편의점 알바를 했다', '유튜브 영상 만드는 걸 좋아한다'처럼 "
                "짧게라도 적어주시면 제가 도와드릴게요 :)"
            ),
        }

    # --- 2. NCS 능력단위별 키워드 매칭 (비정형 문장 구조화) ---
    unit_scores = []
    for unit in data["ncs_competency_units"]:
        matched_kw = []
        for kw in unit["match_keywords"]:
            hit = _keyword_hit(text_norm, kw, groups)
            if hit:
                matched_kw.append({"keyword": kw, "matched_text": hit})
        if matched_kw:
            unit_scores.append(
                {
                    "unit_code": unit["unit_code"],
                    "unit_name": unit["unit_name"],
                    "category_id": unit["category_id"],
                    "job_title": unit["job_title"],
                    "matched_keywords": matched_kw,
                    "match_count": len(matched_kw),
                    "youth_friendly_desc": unit["youth_friendly_desc"],
                }
            )

    if not unit_scores:
        return {
            "status": "no_match",
            "reason": "no_keyword_overlap",
            "followup_question": (
                "말씀해주신 내용을 조금 더 구체적으로 알려주실 수 있을까요? "
                "'어떤 일을 자주 했는지', '무엇을 만들거나 정리했는지' 같은 걸 "
                "적어주시면 더 정확하게 진단할 수 있어요."
            ),
        }

    # --- 3. 다중 직군 매핑 처리 (비중 계산) ---
    category_raw = {}
    for u in unit_scores:
        category_raw[u["category_id"]] = category_raw.get(u["category_id"], 0) + u["match_count"]

    total_hits = sum(category_raw.values())
    category_weights = {c: round(cnt / total_hits, 2) for c, cnt in category_raw.items()}

    # 노이즈컷: 비중 15% 미만 직군은 제외 후 재정규화
    filtered = {c: w for c, w in category_weights.items() if w >= 0.15}
    if not filtered:
        filtered = category_weights
    norm_total = sum(filtered.values())
    category_weights = {c: round(w / norm_total, 2) for c, w in filtered.items()}

    # --- 4. 매칭 신뢰도 계산 ---
    text_len_tokens = max(len(text_stripped.split()), 1)
    density = min(total_hits / text_len_tokens, 1.0)
    diversity_penalty = 1.0 if len(unit_scores) <= 3 else 0.85
    confidence = round(min(0.5 + density * 0.4, 0.95) * diversity_penalty, 2)

    needs_clarification = confidence < 0.6
    if len(category_weights) >= 2:
        sorted_w = sorted(category_weights.values(), reverse=True)
        if sorted_w[0] - sorted_w[1] < 0.15:  # 두 직군이 팽팽하면 되묻기
            needs_clarification = True

    result = {
        "status": "matched",
        "category_weights": category_weights,
        "matched_units": unit_scores,
        "confidence_score": confidence,
        "needs_clarification": needs_clarification,
    }

    if needs_clarification:
        result["clarification_question"] = _build_clarification_question(
            category_weights, unit_scores, data
        )

    return result


def _category_name(cat_id: str, data: dict) -> str:
    for c in data["job_categories"]:
        if c["category_id"] == cat_id:
            return c["category_name"]
    return cat_id


def _build_clarification_question(category_weights, unit_scores, data) -> str:
    top_cats = sorted(category_weights.items(), key=lambda x: -x[1])[:2]
    names = [_category_name(c, data) for c, _ in top_cats]
    job_titles_by_cat = {}
    for u in unit_scores:
        job_titles_by_cat.setdefault(u["category_id"], u["job_title"])

    if len(names) >= 2:
        # 다중 직군 매핑 - 두 직군 사이 확인
        return (
            f"말씀하신 경험이 '{names[0]}'와(과) '{names[1]}' 쪽에 걸쳐 있는 것 같아요. "
            f"혹시 둘 중 어떤 업무를 더 많이, 더 자주 하셨나요? "
            f"(예: {job_titles_by_cat.get(top_cats[0][0], '')} 관련 업무 / "
            f"{job_titles_by_cat.get(top_cats[1][0], '')} 관련 업무)"
        )

    # 단일 직군이지만 매칭 근거(키워드 수)가 적어 확신이 낮은 경우
    cat_id = top_cats[0][0]
    job_title = job_titles_by_cat.get(cat_id, names[0])
    return (
        f"'{job_title}'와(과) 관련된 경험처럼 보이는데, 조금 더 자세히 들려주실 수 있을까요? "
        f"예를 들어 어떤 상황에서, 얼마나 자주 하셨는지 적어주시면 더 정확하게 진단할 수 있어요."
    )


if __name__ == "__main__":
    data, syn = load_data()

    test_cases = [
        "알바하면서 재고 정리랑 포스기 계산을 했다",
        "카페에서 6개월 일했어요 손님 응대도 많이 하고 계산도 했어요",
        "인스타에 사진이랑 영상 편집해서 올리는 거 좋아해요 썸네일도 직접 만들어요",
        "몰라요",
        "그냥 이것저것 했어요",
        "친구들이랑 놀았어요",
    ]

    for t in test_cases:
        print("=" * 60)
        print(f"입력: {t}")
        result = match_input(t, data, syn)
        print(json.dumps(result, ensure_ascii=False, indent=2))
