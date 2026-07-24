# -*- coding: utf-8 -*-
"""
드림패스 (DreamPath) - FastAPI 서버

엔드포인트:
  POST /signup    - 회원가입
  POST /login     - 로그인
  POST /recommend - 문장 입력 -> Step①~④ 전체 추천 파이프라인 실행

실행 방법:
  uvicorn main:app --reload --port 8000

⚠️ 이 프로토타입은 세션 토큰/JWT가 없습니다 - /login 성공 시 user_id를 그대로
   내려주고, /recommend 호출 시 user_id를 body에 실어 보내는 단순한 구조입니다.
   해커톤 프로토타입 범위로는 충분하지만, 실서비스라면 JWT 인증으로 교체 필요.
"""

import os
import sqlite3
import json

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr, Field
from typing import Optional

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


class RecommendRequest(BaseModel):
    text: str
    region: str
    user_id: Optional[str] = None  # 로그인 사용자면 세팅, 비로그인이면 생략 가능
    education_status: Optional[str] = None  # 예: '검정고시 합격', '자퇴', '재학중'
    use_live_api: bool = False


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


@app.post("/recommend")
def recommend_endpoint(req: RecommendRequest):
    """Step①~④ 전체 파이프라인 실행 + Step③ 로드맵 리포트 생성."""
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

    # 매칭 성공한 경우에만 로드맵 리포트 생성 (모호/무관 입력이면 리포트 의미 없음)
    if result.get("status") == "matched":
        roadmap = rg.generate_roadmap_safe(result, education_status=req.education_status)
        result["roadmap_report"] = roadmap["report"]
        result["roadmap_source"] = roadmap["source"]  # "llm" 또는 "template_fallback"

    # 로그인 사용자면 세션도 기록 (감사/이력 목적)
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
