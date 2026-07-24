# -*- coding: utf-8 -*-
"""
드림패스 (DreamPath) - FastAPI 서버

엔드포인트:
  POST /signup    - 회원가입
  POST /login     - 로그인
  POST /extract   - 문장 입력 -> Step①~② 키워드 추출 + 직무 매칭 + skill_gap + support (빠름, 대화 턴마다 호출)
  POST /roadmap   - /extract 결과를 받아 Step③ 로드맵 리포트만 생성 (느림, "결과 보기" 눌렀을 때 1회)
  POST /recommend - [Deprecated] 기존 통합 엔드포인트. /extract + /roadmap로 대체 예정, 당분간 유지.

실행 방법:
  uvicorn main:app --reload --port 8000

⚠️ 이 프로토타입은 세션 토큰/JWT가 없습니다 - /login 성공 시 user_id를 그대로
   내려주고, 각 엔드포인트 호출 시 user_id를 body에 실어 보내는 단순한 구조입니다.
   해커톤 프로토타입 범위로는 충분하지만, 실서비스라면 JWT 인증으로 교체 필요.

📌 변경 이력 (프론트엔드 피드백 반영):
  - /recommend가 매 호출마다 33~34초 걸리는 문제(키워드 매칭 + 로드맵 생성 LLM 호출이
    한 번에 순차 실행됨) 해결을 위해 /extract, /roadmap 두 엔드포인트로 분리.
  - 멀티턴 대화에서 이전 턴 매칭 결과(키워드)를 누적할 수 있도록 prior_matches 필드 추가.
    (주의: 이전 키워드는 이번 턴 결과의 extracted_keywords에 누적만 되고, ranked_jobs
    재산정에는 반영되지 않음 - 직무 재매칭까지 원하면 job_scoring 쪽 별도 확장 필요)
"""

import os
import sqlite3
import json

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr, Field
from typing import Optional, List, Dict, Any, Literal

import auth
import matching_engine as me
import job_scoring as js
import support_recommender as sr
import roadmap_generator as rg

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "dreampath.db")

app = FastAPI(title="DreamPath API")

# 팀원 프론트엔드(채팅 UI)가 다른 포트/도메인에서 호출할 걸 대비해 CORS 허용
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 배포 시엔 실제 프론트 도메인으로 제한 권장
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    return conn


@app.on_event("startup")
def on_startup():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='users'")
    if not cur.fetchone():
        auth.init_schema(conn, os.path.join(BASE_DIR, "schema.sql"))
    conn.close()


# =========================================================
# 요청/응답 스키마
# =========================================================
class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8)
    age: Optional[int] = None
    gender: Optional[str] = None
    region: Optional[str] = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class ExtractRequest(BaseModel):
    """기존 RecommendRequest에서 이름만 변경 + prior_matches 필드 추가."""
    text: str
    region: str
    user_id: Optional[str] = None  # 로그인 사용자면 세팅, 비로그인이면 생략 가능
    education_status: Optional[str] = None  # 예: '검정고시 합격', '자퇴', '재학중'
    use_live_api: bool = False
    # 멀티턴 대화에서 이전 턴까지 누적된 매칭 결과. 프론트가 각 턴마다 /extract 응답을
    # 그대로 모아뒀다가 다음 요청에 실어 보내는 구조 (서버는 세션 상태를 따로 들고 있지 않음).
    prior_matches: Optional[List[Dict[str, Any]]] = None


class RankedJob(BaseModel):
    """job_scoring.recommend_jobs_from_text가 만드는 ranked_jobs 항목.
    matched_units는 job_scoring.py 확인 전까지 Optional로 느슨하게 둠."""
    job_title: str
    category_id: str
    matched_units: Optional[List[str]] = None

    class Config:
        extra = "allow"  # job_scoring.py 미확인 필드(예: score 등)가 있어도 에러 안 나게


class SkillGap(BaseModel):
    job_title: str
    status: str
    have: List[str] = []
    missing: List[str] = []
    # status="no_requirement_data"일 때만 있는 필드
    message: Optional[str] = None
    # status="ok"일 때만 있는 필드
    required_total: Optional[int] = None
    readiness_ratio: Optional[float] = None


class SupportInfo(BaseModel):
    job_title: str
    category_id: str
    region: str
    training: Dict[str, Any]  # {"source", "reason", "courses"}
    welfare: Dict[str, Any]   # {"source", "reason", "benefits"}


class ExtractResult(BaseModel):
    """full_recommendation_pipeline의 반환값과 정확히 일치하는 스키마.
    status가 'matched'가 아니면 step12(job_scoring)의 조기 반환 형태라
    나머지 필드는 없을 수 있음 -> 전부 Optional 처리."""
    status: str
    extraction_source: Optional[str] = None
    extracted_keywords: Optional[List[str]] = None
    ranked_jobs: Optional[List[RankedJob]] = None
    skill_gap: Optional[SkillGap] = None
    support: Optional[SupportInfo] = None

    class Config:
        extra = "allow"


class RoadmapRequest(BaseModel):
    """/extract 응답을 그대로 다시 실어 보내는 요청 스키마."""
    result: ExtractResult
    education_status: Optional[str] = None


# 하위 호환용: 기존 /recommend가 계속 이 스키마를 씀
class RecommendRequest(ExtractRequest):
    pass


# =========================================================
# 내부 유틸
# =========================================================
def _merge_prior_matches(current_keywords: List[str],
                          prior_matches: Optional[List[Dict[str, Any]]]) -> List[str]:
    """이전 턴들의 extracted_keywords(문자열 리스트)와 이번 턴 결과를 누적 병합.
    순서를 유지하면서 중복만 제거 (먼저 나온 게 앞에 오도록 prior -> current 순으로 합침)."""
    merged: List[str] = []
    if prior_matches:
        for prior in prior_matches:
            for kw in prior.get("extracted_keywords") or []:
                if kw not in merged:
                    merged.append(kw)
    for kw in current_keywords or []:
        if kw not in merged:
            merged.append(kw)
    return merged


# =========================================================
# 엔드포인트
# =========================================================
@app.post("/signup")
def signup_endpoint(req: SignupRequest):
    conn = get_conn()
    try:
        user_id = auth.signup(conn, req.email, req.password, req.age, req.gender, req.region)
        return {"user_id": user_id, "message": "회원가입 완료"}
    except auth.AuthError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


@app.post("/login")
def login_endpoint(req: LoginRequest):
    conn = get_conn()
    try:
        user = auth.login(conn, req.email, req.password)
        return user
    except auth.AuthError as e:
        raise HTTPException(status_code=401, detail=str(e))
    finally:
        conn.close()


@app.post("/extract")
def extract_endpoint(req: ExtractRequest):
    """Step①~②: 키워드 추출 + 직무 매칭 + skill_gap + support.
    로드맵 생성은 하지 않으므로 /recommend보다 훨씬 빠르게 응답한다.
    대화 턴마다 호출되는 것을 전제로 한다.
    """
    data, syn = me.load_data()
    skills = sr.load_skill_requirements()

    result = sr.full_recommendation_pipeline(
        text=req.text,
        region=req.region,
        sample_data=data,
        synonyms=syn,
        skill_requirements=skills,
        use_live_api=req.use_live_api,
    )

    # 이전 턴 키워드와 누적 병합 (매칭 성공 시에만 의미가 있음).
    # ranked_jobs/skill_gap/support는 이번 턴 입력 기준 그대로 두고,
    # extracted_keywords만 대화 전체 누적치로 보여준다.
    if result.get("status") == "matched" and req.prior_matches:
        result["extracted_keywords"] = _merge_prior_matches(
            result.get("extracted_keywords", []), req.prior_matches
        )

    if req.user_id:
        conn = get_conn()
        try:
            auth.create_session(conn, user_id=req.user_id,
                                 education_status=req.education_status, region=req.region)
        finally:
            conn.close()

    return result


@app.post("/roadmap")
def roadmap_endpoint(req: RoadmapRequest):
    """Step③: /extract 결과를 받아 로드맵 리포트만 생성.
    LLM 호출이 들어가 느리므로, 프론트에서 "결과 보기" 버튼을 눌렀을 때 1회만 호출한다.
    """
    if req.result.status != "matched":
        raise HTTPException(status_code=400, detail="매칭되지 않은 결과로는 로드맵을 생성할 수 없습니다.")

    result_dict = req.result.dict(exclude_none=True)
    roadmap = rg.generate_roadmap_safe(result_dict, education_status=req.education_status)
    return {
        "roadmap_report": roadmap["report"],
        "roadmap_source": roadmap["source"],  # "llm" 또는 "template_fallback"
    }


@app.post("/recommend")
def recommend_endpoint(req: RecommendRequest):
    """[Deprecated] Step①~④ 전체 파이프라인 실행 + Step③ 로드맵 리포트 생성.
    프론트가 /extract + /roadmap 전환을 완료하면 제거 예정.
    """
    data, syn = me.load_data()
    skills = sr.load_skill_requirements()

    result = sr.full_recommendation_pipeline(
        text=req.text,
        region=req.region,
        sample_data=data,
        synonyms=syn,
        skill_requirements=skills,
        use_live_api=req.use_live_api,
    )

    if result.get("status") == "matched":
        roadmap = rg.generate_roadmap_safe(result, education_status=req.education_status)
        result["roadmap_report"] = roadmap["report"]
        result["roadmap_source"] = roadmap["source"]

    if req.user_id:
        conn = get_conn()
        try:
            auth.create_session(conn, user_id=req.user_id,
                                 education_status=req.education_status, region=req.region)
        finally:
            conn.close()

    return result


@app.get("/health")
def health():
    return {"status": "ok"}
