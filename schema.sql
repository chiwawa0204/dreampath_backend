-- =========================================================
-- 드림패스 (DreamPath) 데이터베이스 스키마
-- 학교 밖 청소년 AI 진로 페이스메이커 서비스
-- =========================================================

-- ---------------------------------------------------------
-- 0. 사용자 계정 (로그인 시스템)
-- ---------------------------------------------------------
CREATE TABLE users (
    user_id         TEXT PRIMARY KEY,      -- UUID
    email           TEXT UNIQUE NOT NULL,
    password_hash   TEXT NOT NULL,         -- bcrypt 해시 (평문 저장 절대 금지)
    age             INTEGER,
    gender          TEXT,                  -- '남성'|'여성'|'기타'|'응답안함'
    region          TEXT,                  -- 거주 지역 (시/군/구)
    created_at      TEXT DEFAULT (datetime('now'))
);

-- ---------------------------------------------------------
-- 1. 직군 마스터 (4개 직군 고정 — 문제 정의서 요구사항)
-- ---------------------------------------------------------
CREATE TABLE job_categories (
    category_id     TEXT PRIMARY KEY,      -- 'tech_sw' | 'creative' | 'service_fb' | 'admin'
    category_name   TEXT NOT NULL,         -- 표시용 한글명 (예: '기술/SW 분야')
    sub_jobs        TEXT NOT NULL          -- JSON 배열 문자열, 예: '["웹/앱 개발","데이터 라벨링"]'
);

-- ---------------------------------------------------------
-- 2. NCS 능력단위 (NCS Open API 연동 결과 캐시 + 매칭용 키워드)
-- ---------------------------------------------------------
CREATE TABLE ncs_competency_units (
    unit_code           TEXT PRIMARY KEY,   -- NCS 능력단위 코드 (예: '1301010201_20v4')
    unit_name           TEXT NOT NULL,      -- 능력단위명 (예: '매장 판매관리')
    category_id         TEXT NOT NULL,      -- FK -> job_categories
    job_title           TEXT,               -- 연관 직업명 (예: '바리스타')
    description          TEXT,              -- 능력단위 정의
    match_keywords      TEXT NOT NULL,      -- JSON 배열, 구어체 매칭용 키워드
                                            -- 예: '["포스기","계산","결제","캐셔"]'
    youth_friendly_desc TEXT,               -- 청소년 눈높이 쉬운 설명 (요구사항 ④)
    FOREIGN KEY (category_id) REFERENCES job_categories(category_id)
);

-- ---------------------------------------------------------
-- 3. HRD-Net 훈련과정 (국비지원 직업훈련, 실시간 조회 캐시)
-- ---------------------------------------------------------
CREATE TABLE training_courses (
    course_id       TEXT PRIMARY KEY,
    course_name     TEXT NOT NULL,
    provider        TEXT,                  -- 훈련기관명
    unit_code       TEXT,                  -- FK -> ncs_competency_units (관련 능력단위)
    category_id     TEXT NOT NULL,         -- FK -> job_categories
    region          TEXT,                  -- 훈련 지역 (없으면 전국 온라인)
    duration_weeks  INTEGER,
    cost_support    TEXT,                  -- 예: '국민내일배움카드 100% 지원'
    apply_url       TEXT,
    FOREIGN KEY (unit_code) REFERENCES ncs_competency_units(unit_code),
    FOREIGN KEY (category_id) REFERENCES job_categories(category_id)
);

-- ---------------------------------------------------------
-- 4. 복지 혜택 (꿈드림/정부24, 지역 기반)
-- ---------------------------------------------------------
CREATE TABLE welfare_benefits (
    benefit_id      TEXT PRIMARY KEY,
    benefit_name    TEXT NOT NULL,
    provider        TEXT,                  -- 예: '부천시청소년지원센터'
    region          TEXT NOT NULL,         -- 시/군/구 단위
    benefit_type    TEXT NOT NULL,         -- '교통비'|'주거'|'학습지원'|'자립수당' 등
    amount_desc     TEXT,                  -- 예: '월 5만원 교통카드 충전'
    eligibility     TEXT,                  -- 자격 요건 텍스트
    apply_url       TEXT
);

-- ---------------------------------------------------------
-- 5. 사용자 세션 (로그인 사용자 또는 비로그인 익명 세션 모두 지원)
-- ---------------------------------------------------------
CREATE TABLE user_sessions (
    session_id      TEXT PRIMARY KEY,      -- UUID
    user_id         TEXT,                  -- FK -> users (로그인 시 채워짐, 비로그인이면 NULL)
    education_status TEXT,                 -- '자퇴'|'검정고시 합격'|'재학중' 등
    region          TEXT,                  -- 사용자 거주 지역 (비로그인 시 직접 입력)
    created_at      TEXT DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

-- ---------------------------------------------------------
-- 6. 사용자 원문 입력 (구어체 경험/관심사 텍스트 원본 보존)
-- ---------------------------------------------------------
CREATE TABLE user_inputs (
    input_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      TEXT NOT NULL,
    raw_text        TEXT NOT NULL,         -- 예: '알바하면서 재고 정리랑 포스기 계산을 했다'
    input_type      TEXT NOT NULL,         -- 'experience' | 'interest'
    created_at      TEXT DEFAULT (datetime('now')),
    FOREIGN KEY (session_id) REFERENCES user_sessions(session_id)
);

-- ---------------------------------------------------------
-- 7. 역량 진단 결과 (2단계 매칭 로직의 산출물)
-- ---------------------------------------------------------
CREATE TABLE competency_diagnoses (
    diagnosis_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    input_id             INTEGER NOT NULL,
    category_id          TEXT NOT NULL,     -- 매칭된 직군
    unit_code            TEXT,              -- 매칭된 NCS 능력단위
    matched_action       TEXT,              -- 추출된 핵심 행위 (예: '결제 처리')
    weight_ratio         REAL,              -- 다중 직군 매핑 시 비중 (예: 0.7)
    confidence_score     REAL NOT NULL,     -- 0.0 ~ 1.0
    needs_clarification  INTEGER DEFAULT 0, -- confidence 낮을 때 1 (되묻기 트리거)
    clarification_question TEXT,            -- 되묻는 질문 텍스트
    FOREIGN KEY (input_id) REFERENCES user_inputs(input_id),
    FOREIGN KEY (category_id) REFERENCES job_categories(category_id),
    FOREIGN KEY (unit_code) REFERENCES ncs_competency_units(unit_code)
);

-- ---------------------------------------------------------
-- 8. 로드맵 리포트 (LLM 생성 최종 산출물, 요구사항 ③)
-- ---------------------------------------------------------
CREATE TABLE roadmap_reports (
    report_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id          TEXT NOT NULL,
    step1_current_status TEXT,             -- 현재 상태 요약
    step2_education_plan TEXT,             -- 검정고시/학력 보완 계획
    step3_training_plan  TEXT,             -- 추천 직업훈련·자격증 (course_id 참조 포함)
    step4_welfare_plan   TEXT,             -- 연계 복지 혜택 (benefit_id 참조 포함)
    generated_at         TEXT DEFAULT (datetime('now')),
    FOREIGN KEY (session_id) REFERENCES user_sessions(session_id)
);
