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

📌 변경 이력 (프론트엔드 피드백 반영):
  - 프론트가 학력 계획/훈련 추천/복지 혜택을 각각 독립된 카드로 렌더링하고 있어서,
    마크다운 통짜 텍스트 대신 구조화된 JSON 필드
    (current_status_summary, education_plan, training_recommendation, welfare_benefits)
    로 응답하도록 변경. 다만 기존 /recommend(Deprecated)가 markdown "report"를
    계속 기대할 수 있어, 구조화된 필드로부터 마크다운을 조립하는 하위 호환 필드도
    함께 반환함.
"""

import os
import json
import re

try:
    import anthropic
except ImportError:
    anthropic = None

API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")

ROADMAP_FIELDS = [
    "current_status_summary",
    "education_plan",
    "training_recommendation",
    "welfare_benefits",
]

SYSTEM_PROMPT = """당신은 학교 밖 청소년을 위한 AI 진로 페이스메이커 "드림패스"입니다.
사용자의 역량 진단 결과를 바탕으로, 따뜻하고 친근한 톤으로 4단계 자립 로드맵을 작성하세요.

# 리포트 구성 (반드시 이 4가지 항목을 모두 채울 것)
1. current_status_summary - 사용자가 보여준 경험/역량을 인정하고 요약
2. education_plan - education_status를 참고해 검정고시 등 다음 학력 단계 제안
   (이미 검정고시 합격했으면 이 항목은 간단히 "학력 요건은 충족하셨어요"로 넘어가기)
3. training_recommendation - 아래 "훈련과정" 데이터 기반, 부족 역량과 연결지어 추천
4. welfare_benefits - 아래 "복지혜택" 데이터 기반 추천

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

# 출력 형식 (반드시 지킬 것)
아래 키를 정확히 가진 JSON 객체 하나만 출력하세요. 코드블록(```), 설명, 다른 텍스트를
절대 앞뒤에 붙이지 마세요. 각 값은 마크다운 헤더 없이 순수 자연어 문단(줄바꿈 가능)입니다.

{
  "current_status_summary": "...",
  "education_plan": "...",
  "training_recommendation": "...",
  "welfare_benefits": "..."
}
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


def _parse_roadmap_json(raw_text: str) -> dict:
    """LLM 출력에서 JSON 객체를 파싱. 혹시 코드블록으로 감싸서 오는 경우까지 방어."""
    text = raw_text.strip()
    # ```json ... ``` 또는 ``` ... ``` 로 감싸서 온 경우 벗겨내기
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if fence_match:
        text = fence_match.group(1)

    parsed = json.loads(text)  # 실패하면 JSONDecodeError -> 상위에서 캐치해 폴백 처리

    missing = [k for k in ROADMAP_FIELDS if k not in parsed]
    if missing:
        raise ValueError(f"LLM 응답에 필수 필드 누락: {missing}")

    return {k: parsed[k] for k in ROADMAP_FIELDS}


def generate_roadmap_report(pipeline_result: dict, education_status: str = None,
                             model: str = "claude-sonnet-4-6", max_tokens: int = 1500) -> dict:
    """support_recommender.full_recommendation_pipeline()의 결과를 받아서
    4단계 구조화된 로드맵(dict)을 생성합니다.
    반환값 키: current_status_summary, education_plan, training_recommendation, welfare_benefits
    """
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
    raw_text = resp.content[0].text.strip()
    return _parse_roadmap_json(raw_text)


def _roadmap_dict_to_markdown(roadmap: dict) -> str:
    """구조화된 roadmap dict -> 기존 markdown 리포트 형식으로 변환.
    Deprecated /recommend가 계속 'report' 필드를 기대할 수 있어 하위 호환용으로 유지."""
    return "\n\n".join([
        f"## 1. 현재 상태\n{roadmap['current_status_summary']}",
        f"## 2. 학력 보완 계획\n{roadmap['education_plan']}",
        f"## 3. 추천 훈련·자격증\n{roadmap['training_recommendation']}",
        f"## 4. 연계 가능한 복지 혜택\n{roadmap['welfare_benefits']}",
    ])


def generate_roadmap_safe(pipeline_result: dict, education_status: str = None) -> dict:
    """LLM 호출/파싱 실패 시(키 없음, JSON 파싱 실패 등) 최소한의 규칙 기반 리포트로 폴백.

    반환값:
      {
        "source": "llm" | "template_fallback",
        "reason": str | None,           # 폴백일 때만 채워짐
        "roadmap": { ...4개 구조화 필드... },
        "report": "...",                 # roadmap을 마크다운으로 합친 하위 호환용 문자열
      }
    """
    try:
        roadmap = generate_roadmap_report(pipeline_result, education_status)
        return {
            "source": "llm",
            "reason": None,
            "roadmap": roadmap,
            "report": _roadmap_dict_to_markdown(roadmap),
        }
    except Exception as e:
        roadmap = _fallback_template_roadmap(pipeline_result, education_status)
        return {
            "source": "template_fallback",
            "reason": str(e),
            "roadmap": roadmap,
            "report": _roadmap_dict_to_markdown(roadmap),
        }


def _fallback_template_roadmap(pipeline_result: dict, education_status: str = None) -> dict:
    """LLM 없이도 최소한의 4단계 구조를 보여주는 규칙 기반 폴백. 구조화된 dict로 반환."""
    top_job = pipeline_result["ranked_jobs"][0]
    gap = pipeline_result.get("skill_gap", {})
    support = pipeline_result.get("support", {})

    current_status_summary = (
        f"말씀해주신 경험에서 {', '.join(pipeline_result.get('extracted_keywords', []))} "
        f"관련 역량이 확인됐어요. 그 결과 '{top_job['job_title']}' 직무가 가장 잘 맞아 보여요."
    )

    education_plan = (
        f"현재 학력 상태: {education_status or '미입력'}. "
        "검정고시가 아직이라면 학습 지원 프로그램부터 알아보는 걸 추천해요."
    )

    training_lines = []
    for c in support.get("training", {}).get("courses", [])[:3]:
        tag = "" if c.get("verified") else " (예시 - 실제 신청 전 확인 필요)"
        training_lines.append(f"- {c['course_name']} ({c['provider']}){tag}")
    if gap.get("missing"):
        training_lines.append(f"\n부족한 역량: {', '.join(gap['missing'][:5])}")
    training_recommendation = "\n".join(training_lines) if training_lines else "추천할 훈련과정 정보가 아직 없어요."

    welfare_lines = []
    for b in support.get("welfare", {}).get("benefits", []):
        tag = "" if b.get("verified") else " (예시 - 실제 조건 확인 필요)"
        welfare_lines.append(f"- {b['benefit_name']} ({b['provider']}){tag}")
    welfare_benefits_text = "\n".join(welfare_lines) if welfare_lines else "연계 가능한 복지 혜택 정보가 아직 없어요."

    return {
        "current_status_summary": current_status_summary,
        "education_plan": education_plan,
        "training_recommendation": training_recommendation,
        "welfare_benefits": welfare_benefits_text,
    }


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
    print(json.dumps(result["roadmap"], ensure_ascii=False, indent=2))
