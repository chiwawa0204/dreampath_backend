# -*- coding: utf-8 -*-
"""
드림패스 (DreamPath) - Step③ LLM 기반 맞춤형 자립 로드맵 리포트 생성

요구사항③: 현재 상태 -> 검정고시/학력보완계획 -> 추천 훈련·자격증 -> 복지혜택
순서로 이어지는 자연어 기반 개인 맞춤형 성장 가이드라인 생성.

⚠️ 정직성 안전장치: sample_data.json의 training_courses/welfare_benefits에는
"verified" 필드(true=실제 API로 확인됨, false=검증 안 된 예시 데이터)가 있습니다.
이 리포트는 verified=false인 항목을 절대 확정적 사실로 서술하지 않고,
"예시로는 ~가 있어요, 실제 신청 전 꼭 최신 정보를 확인하세요" 같은 헤지 표현을 쓰도록
프롬프트에 명시했습니다. verified=true인 항목만 비교적 자신있게 서술합니다.
"""

import os
import json

try:
    import anthropic
except ImportError:
    anthropic = None

API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")

SYSTEM_PROMPT = """당신은 학교 밖 청소년을 위한 AI 진로 페이스메이커 "드림패스"입니다.
사용자의 역량 진단 결과를 바탕으로, 따뜻하고 친근한 톤으로 4단계 자립 로드맵을 작성하세요.

# 리포트 구성 (반드시 이 4단계 순서를 지킬 것)
1. **현재 상태** - 사용자가 보여준 경험/역량을 인정하고 요약
2. **학력 보완 계획** - education_status를 참고해 검정고시 등 다음 학력 단계 제안
   (이미 검정고시 합격했으면 이 단계는 간단히 "학력 요건은 충족하셨어요"로 넘어가기)
3. **추천 훈련·자격증** - 아래 "훈련과정" 데이터 기반, 부족 역량과 연결지어 추천
4. **연계 가능한 복지 혜택** - 아래 "복지혜택" 데이터 기반 추천

# 톤 & 언어 (요구사항④ Youth-Friendly)
- 어려운 행정/직무 용어는 쉬운 말로 풀어서 설명
- 잔소리하듯 말하지 말고, 곁에서 같이 계획 짜주는 친구처럼
- 단정적인 명령형("~하세요") 대신 제안형("~해보는 건 어떨까요") 위주로

# ⚠️ 매우 중요한 사실 정확성 규칙
- 각 훈련과정/복지혜택 항목에는 "verified" 값이 있습니다.
  - verified=true: 실제 공공 API로 확인된 정보 -> 비교적 확정적으로 서술 가능
  - verified=false: 아직 검증 안 된 예시 데이터 -> **절대 확정적 사실처럼 말하지 말 것**.
    반드시 "예를 들면 ~같은 형태가 있을 수 있어요", "정확한 금액/조건은 꼭 다시
    확인해보세요" 같은 헤지 표현을 쓰세요. 금액이나 자격조건 숫자를 단정적으로
    말하지 마세요.
- 존재하지 않는 정보를 지어내지 마세요. 주어진 데이터에 없는 내용은 언급하지 마세요.

# 출력 형식
마크다운 헤더(##) 4개로 구분된 자연어 리포트. JSON이나 코드블록 없이 순수 텍스트로.
"""


def _build_user_message(pipeline_result: dict, education_status: str = None) -> str:
    top_job = pipeline_result["ranked_jobs"][0]
    gap = pipeline_result.get("skill_gap", {})
    support = pipeline_result.get("support", {})

    payload = {
        "사용자_교육상태": education_status or "미입력",
        "추출된_키워드": pipeline_result.get("extracted_keywords", []),
        "추천_직무_순위": pipeline_result.get("ranked_jobs", []),
        "1순위_직무": top_job["job_title"],
        "보유_역량": gap.get("have", []),
        "부족_역량": gap.get("missing", []),
        "훈련과정": support.get("training", {}).get("courses", []),
        "복지혜택": support.get("welfare", {}).get("benefits", []),
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def generate_roadmap_report(pipeline_result: dict, education_status: str = None,
                             model: str = "claude-sonnet-4-6", max_tokens: int = 1500) -> str:
    """support_recommender.full_recommendation_pipeline()의 결과를 받아서
    4단계 자연어 로드맵 리포트를 생성합니다."""
    if pipeline_result.get("status") != "matched":
        raise ValueError("로드맵 생성은 status='matched'인 결과에만 가능합니다.")

    if anthropic is None:
        raise RuntimeError("anthropic 패키지가 필요합니다: pip install anthropic")
    if not API_KEY:
        raise RuntimeError("ANTHROPIC_API_KEY가 설정되지 않았습니다.")

    client = anthropic.Anthropic(api_key=API_KEY)
    user_message = _build_user_message(pipeline_result, education_status)

    resp = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_message}],
    )
    return resp.content[0].text.strip()


def generate_roadmap_safe(pipeline_result: dict, education_status: str = None) -> dict:
    """LLM 호출 실패 시(키 없음 등) 최소한의 규칙 기반 리포트로 폴백."""
    try:
        report = generate_roadmap_report(pipeline_result, education_status)
        return {"source": "llm", "report": report}
    except Exception as e:
        report = _fallback_template_report(pipeline_result, education_status)
        return {"source": "template_fallback", "reason": str(e), "report": report}


def _fallback_template_report(pipeline_result: dict, education_status: str = None) -> str:
    """LLM 없이도 최소한의 4단계 구조를 보여주는 규칙 기반 폴백 리포트."""
    top_job = pipeline_result["ranked_jobs"][0]
    gap = pipeline_result.get("skill_gap", {})
    support = pipeline_result.get("support", {})

    lines = ["## 1. 현재 상태",
             f"말씀해주신 경험에서 {', '.join(pipeline_result.get('extracted_keywords', []))} "
             f"관련 역량이 확인됐어요. 그 결과 '{top_job['job_title']}' 직무가 가장 잘 맞아 보여요.",
             "",
             "## 2. 학력 보완 계획",
             f"현재 학력 상태: {education_status or '미입력'}. "
             "검정고시가 아직이라면 학습 지원 프로그램부터 알아보는 걸 추천해요.",
             "",
             "## 3. 추천 훈련·자격증"]

    for c in support.get("training", {}).get("courses", [])[:3]:
        tag = "" if c.get("verified") else " (예시 - 실제 신청 전 확인 필요)"
        lines.append(f"- {c['course_name']} ({c['provider']}){tag}")

    if gap.get("missing"):
        lines.append(f"\n부족한 역량: {', '.join(gap['missing'][:5])}")

    lines += ["", "## 4. 연계 가능한 복지 혜택"]
    for b in support.get("welfare", {}).get("benefits", []):
        tag = "" if b.get("verified") else " (예시 - 실제 조건 확인 필요)"
        lines.append(f"- {b['benefit_name']} ({b['provider']}){tag}")

    return "\n".join(lines)


if __name__ == "__main__":
    import matching_engine as me
    import support_recommender as sr

    data, syn = me.load_data()
    skills = sr.load_skill_requirements()

    pipeline_result = sr.full_recommendation_pipeline(
        "빵집에서 알바하면서 반죽이랑 오븐 다루는 일을 했어요",
        region="인천 부평구", sample_data=data, synonyms=syn, skill_requirements=skills,
        use_live_api=False,
    )

    result = generate_roadmap_safe(pipeline_result, education_status="검정고시 준비중")
    print(f"[생성 방식: {result['source']}]")
    print(result["report"])
