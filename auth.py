# -*- coding: utf-8 -*-
"""
드림패스 (DreamPath) - 사용자 인증 (회원가입/로그인)

- 비밀번호는 반드시 bcrypt로 해싱해서 저장합니다 (평문 저장 금지).
- 이 프로토타입은 세션 토큰/JWT 없이 user_id를 그대로 반환하는 단순한 방식입니다.
  실서비스라면 JWT나 세션 쿠키로 교체해야 하지만, 해커톤 프로토타입 범위에서는
  충분합니다 - 필요하면 나중에 JWT로 바꾸는 것도 어렵지 않습니다.
"""

import sqlite3
import uuid
import re

try:
    import bcrypt
except ImportError:
    bcrypt = None


class AuthError(Exception):
    pass


EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def init_schema(conn: sqlite3.Connection, schema_path: str):
    with open(schema_path, encoding="utf-8") as f:
        conn.executescript(f.read())


def hash_password(plain_password: str) -> str:
    if bcrypt is None:
        raise RuntimeError("bcrypt 패키지가 필요합니다: pip install bcrypt")
    return bcrypt.hashpw(plain_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    if bcrypt is None:
        raise RuntimeError("bcrypt 패키지가 필요합니다: pip install bcrypt")
    return bcrypt.checkpw(plain_password.encode("utf-8"), password_hash.encode("utf-8"))


def signup(conn: sqlite3.Connection, email: str, password: str,
           age: int = None, gender: str = None, region: str = None) -> str:
    """회원가입. 성공하면 user_id 반환, 실패하면 AuthError."""
    if not EMAIL_REGEX.match(email):
        raise AuthError("올바른 이메일 형식이 아닙니다.")
    if len(password) < 8:
        raise AuthError("비밀번호는 최소 8자 이상이어야 합니다.")

    cur = conn.cursor()
    cur.execute("SELECT user_id FROM users WHERE email = ?", (email,))
    if cur.fetchone():
        raise AuthError("이미 가입된 이메일입니다.")

    user_id = str(uuid.uuid4())
    password_hash = hash_password(password)
    cur.execute(
        "INSERT INTO users (user_id, email, password_hash, age, gender, region) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, email, password_hash, age, gender, region),
    )
    conn.commit()
    return user_id


def login(conn: sqlite3.Connection, email: str, password: str) -> dict:
    """로그인. 성공하면 사용자 정보 dict 반환, 실패하면 AuthError."""
    cur = conn.cursor()
    cur.execute(
        "SELECT user_id, email, password_hash, age, gender, region FROM users WHERE email = ?",
        (email,),
    )
    row = cur.fetchone()
    if not row:
        raise AuthError("가입되지 않은 이메일입니다.")

    user_id, db_email, password_hash, age, gender, region = row
    if not verify_password(password, password_hash):
        raise AuthError("비밀번호가 일치하지 않습니다.")

    return {
        "user_id": user_id, "email": db_email,
        "age": age, "gender": gender, "region": region,
    }


def create_session(conn: sqlite3.Connection, user_id: str = None,
                    education_status: str = None, region: str = None) -> str:
    """로그인 사용자 또는 익명 사용자의 세션 생성."""
    session_id = str(uuid.uuid4())
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO user_sessions (session_id, user_id, education_status, region) "
        "VALUES (?, ?, ?, ?)",
        (session_id, user_id, education_status, region),
    )
    conn.commit()
    return session_id


if __name__ == "__main__":
    import os

    conn = sqlite3.connect(":memory:")
    init_schema(conn, os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql"))

    print("=" * 60)
    print("[테스트1] 정상 회원가입")
    uid = signup(conn, "test@example.com", "password1234", age=19, gender="남성", region="경기도 부천시")
    print("가입된 user_id:", uid)

    print("=" * 60)
    print("[테스트2] 중복 이메일 가입 시도 (실패해야 정상)")
    try:
        signup(conn, "test@example.com", "another1234")
        print("버그! 중복 가입이 막히지 않음")
    except AuthError as e:
        print("정상 차단:", e)

    print("=" * 60)
    print("[테스트3] 정상 로그인")
    user = login(conn, "test@example.com", "password1234")
    print("로그인 성공:", user)

    print("=" * 60)
    print("[테스트4] 잘못된 비밀번호 (실패해야 정상)")
    try:
        login(conn, "test@example.com", "wrongpassword")
        print("버그! 틀린 비밀번호로 로그인 성공함")
    except AuthError as e:
        print("정상 차단:", e)

    print("=" * 60)
    print("[테스트5] 세션 생성")
    sid = create_session(conn, user_id=uid, education_status="검정고시 합격", region="경기도 부천시")
    print("session_id:", sid)
