# -*- coding: utf-8 -*-
"""
드림패스 (DreamPath) - LLM 기반 경험/역량 키워드 추출 (Step ①)

matching_engine.py의 룰 기반 매칭은 생활 경험 표현(포스기, 재고정리 등)엔 강하지만
기술 고유명사(Python, React, Spring 등)처럼 계속 새로 생기는 용어에는 약합니다.
이 모듈은 Claude API로 자연어 문장에서 기술/역량 키워드를 직접 추출합니다.

matching_engine.match_input()과 동일한 출력 스키마(status/category_weights/
confidence_score/needs_clarification)를 맞춰서, 두 추출기를 서로 바꿔 끼울 수 있게
설계했습니다 - 다운스트림(NCS007 검색, 점수계산)에서는 어느 쪽 결과든 똑같이 처리 가능.

주의:
- 실제 ANTHROPIC_API_KEY는 코드에 하드코딩하지 않습니다. 환경변수/Colab Secrets로 관리하세요.
- 이 파일은 sandbox 환경에서 실제 키가 없어 mock으로만 검증했습니다.
"""

import os
import json

try:
    import anthropic
except ImportError:
    anthropic = None

API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")

SYSTEM_PROMPT = """당신은 학교 밖 청소년의 경험/관심사 문장에서 직무 역량 키워드를 추출하는 도우미입니다.

# 작업
사용자가 입력한 자연어 문장에서:
1. 언급된 기술/도구/활동 키워드를 모두 추출하세요 (프로그래밍 언어, 프레임워크, 도구, 구체 활동명 등)
2. 아래 4개 직군 중 가장 관련 있는 직군을 추정하세요:
   - tech_sw: 웹/앱 개발, 데이터 라벨링
   - creative: 영상 편집, 소셜미디어 콘텐츠 기획/디자인
   - service_fb: 바리스타, 제과제빵, 매장 운영 관리
   - admin: 일반 사무, 고객 서비스(CS) 관리
3. 경험이 여러 직군에 걸치면 category_weights에 비중(합계 1.0)으로 나누어 표현하세요.
4. 입력이 너무 짧거나("몰라요", "그냥" 등) 키워드를 추출할 근거가 전혀 없으면
   status를 "needs_followup"으로 하고 needs_clarification=true, 되묻는 질문을 만드세요.
5. 키워드가 1개뿐이거나 애매해서 확신이 낮으면 needs_clarification=true로 하고
   구체적으로 되묻는 질문을 만드세요 (신뢰도 낮음을 사용자에게 티내지 말고 자연스럽게).

# 출력 형식
다른 설명 없이 아래 JSON 형식만 출력하세요 (마크다운 코드블록 금지):

{
  "status": "matched" | "needs_followup",
  "keywords": ["추출된 키워드1", "키워드2"],
  "category_weights": {"tech_sw": 0.7, "admin": 0.3},
  "confidence_score": 0.85,
  "needs_clarification": false,
  "clarification_question": null
}

# 예시

입력: "Python과 MySQL을 활용하여 웹 프로젝트를 진행했고 React를 이용해 쇼핑몰을 개발했습니다."
출력: {"status":"matched","keywords":["Python","MySQL","React","REST API","웹 개발","데이터베이스"],"category_weights":{"tech_sw":1.0},"confidence_score":0.92,"needs_clarification":false,"clarification_question":null}

입력: "인스타에 사진이랑 영상 편집해서 올리는 거 좋아해요 썸네일도 직접 만들어요"
출력: {"status":"matched","keywords":["영상 편집","썸네일 제작","SNS 콘텐츠 기획"],"category_weights":{"creative":1.0},"confidence_score":0.88,"needs_clarification":false,"clarification_question":null}

입력: "카페에서 6개월 일했어요 손님 응대도 많이 하고 계산도 했어요"
출력: {"status":"matched","keywords":["고객 응대","포스 계산","매장 운영"],"category_weights":{"service_fb":0.6,"admin":0.4},"confidence_score":0.75,"needs_clarification":false,"clarification_question":null}

입력: "몰라요"
출력: {"status":"needs_followup","keywords":[],"category_weights":{},"confidence_score":0.0,"needs_clarification":true,"clarification_question":"구체적인 경험이 바로 안 떠올라도 괜찮아요! 예를 들어 '편의점 알바를 했다', '유튜브 영상 만드는 걸 좋아한다'처럼 짧게라도 적어주시면 제가 도와드릴게요 :)"}

입력: "코딩 좀 해봄"
출력: {"status":"matched","keywords":["코딩"],"category_weights":{"tech_sw":1.0},"confidence_score":0.45,"needs_clarification":true,"clarification_question":"어떤 종류의 코딩을 해보셨나요? 예를 들어 홈페이지를 만들어봤는지, 게임을 만들어봤는지, 어떤 언어를 써봤는지 알려주시면 더 정확하게 추천해드릴 수 있어요."}
"""


def extract_keywords_llm(text: str, model: str = "claude-sonnet-4-6", max_tokens: int = 500) -> dict:
    """자연어 문장에서 기술/역량 키워드 추출 (Claude API 사용)."""
    if anthropic is None:
        raise RuntimeError("anthropic 패키지가 필요합니다: pip install anthropic")
    if not API_KEY:
        raise RuntimeError("ANTHROPIC_API_KEY가 설정되지 않았습니다.")

    client = anthropic.Anthropic(api_key=API_KEY)
    resp = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": text}],
    )
    raw_text = resp.content[0].text.strip()

    # 혹시 모델이 마크다운 코드블록으로 감싸면 제거
    if raw_text.startswith("```"):
        raw_text = raw_text.strip("`").strip()
        if raw_text.startswith("json"):
            raw_text = raw_text[4:].strip()

    return json.loads(raw_text)


def extract_keywords_safe(text: str, matching_engine_module=None, sample_data=None, synonyms=None) -> dict:
    """LLM 추출을 우선 시도하고, 실패하면(키 미설정/네트워크 오류/JSON 파싱 실패 등)
    matching_engine.py의 룰 기반 매칭으로 폴백합니다.
    matching_engine_module: import한 matching_engine 모듈 객체
    """
    try:
        result = extract_keywords_llm(text)
        return {"source": "llm", "data": result}
    except Exception as e:
        if matching_engine_module and sample_data is not None and synonyms is not None:
            fallback_result = matching_engine_module.match_input(text, sample_data, synonyms)
            return {"source": "rule_based_fallback", "reason": str(e), "data": fallback_result}
        return {"source": "error", "reason": str(e), "data": None}


if __name__ == "__main__":
    # 실제 네트워크 호출 없이 폴백 로직만 점검 (키가 없으므로 바로 폴백 경로로 감)
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import matching_engine as me

    data, syn = me.load_data()
    result = extract_keywords_safe(
        "Python과 MySQL을 활용하여 웹 프로젝트를 진행했습니다",
        matching_engine_module=me,
        sample_data=data,
        synonyms=syn,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
