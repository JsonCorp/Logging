import os
import json
import uuid
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, StreamingResponse
import anthropic

app = FastAPI(title="Android Log Analyzer")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- DB 초기화 ---
DB_PATH = Path(__file__).parent.parent / "data" / "history.db"
DB_PATH.parent.mkdir(exist_ok=True)

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                title TEXT,
                log_type TEXT,
                created_at TEXT,
                summary TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT,
                role TEXT,
                content TEXT,
                created_at TEXT,
                FOREIGN KEY (session_id) REFERENCES sessions(id)
            )
        """)
        conn.commit()

init_db()

# --- Claude 클라이언트 ---
client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", ""))

# --- 로그 타입별 시스템 프롬프트 ---
SYSTEM_PROMPTS = {
    "logcat": """당신은 Android logcat 로그 분석 전문가입니다.

로그가 입력되면 다음을 수행하세요:

1. **상태값/이벤트 패턴 추출**
   - `[onXxxChanged]`, `[onXxxEvent]` 패턴의 상태 변화 이벤트
   - `= UPPER_CASE_VALUE` 형태의 상수 상태값
   - 타임스탬프, 태그, 이벤트명, 상태값을 표로 정리

2. **에러/경고 분석**
   - E/, W/ 레벨 로그 우선 강조
   - Exception, Error, FATAL 키워드 주변 맥락 분석

3. **상태 전환 흐름**
   - 이벤트 타입별 상태값 변화 순서를 화살표로 표시
   - GRANTED/ENABLED/CONNECTED → 초록, REVOKED/ERROR/FAIL → 빨강, PENDING/WAITING → 노랑

4. **요약**
   - 총 이벤트 수, 에러 수, 시간 범위
   - 가장 빈번한 이벤트 Top 3
   - 의심스러운 패턴 (짧은 시간 내 반복 상태 전환 등)

응답은 마크다운으로 구조화해서 제공하세요. 표, 코드블록, 강조를 적극 활용하세요.""",

    "anr": """당신은 Android ANR(Application Not Responding) 및 Crash dump 분석 전문가입니다.

입력된 ANR/Crash 덤프를 분석하여:

1. **핵심 원인 파악**
   - 메인 스레드 블로킹 원인 (ANR의 경우)
   - Exception 타입과 발생 위치 (Crash의 경우)
   - 가장 중요한 스택 트레이스 강조

2. **스택 트레이스 분석**
   - 앱 코드 관련 프레임을 시스템 프레임과 구분
   - 문제 발생 지점을 명확히 지정 (파일명:라인번호)

3. **스레드 상태 분석** (ANR)
   - 데드락 가능성 체크
   - 잠금 보유/대기 관계 분석

4. **재현 조건 추정**
   - 발생 시점의 시스템 상태 (메모리, CPU 등)
   - 재현 가능성이 높은 시나리오 제안

5. **해결 방안**
   - 단기 수정 방안 (코드 레벨)
   - 장기 개선 방안 (아키텍처 레벨)

응답은 **핵심 원인 → 상세 분석 → 해결 방안** 순서로 작성하세요.""",

    "state_event": """당신은 Android 앱의 상태값/이벤트 로그 분석 전문가입니다.

특히 다음 패턴에 집중하세요:
- `onXxxChanged`, `onXxxEvent` 콜백 로그
- `mbcpUIEvent`, `networkState` 등 상태값 변수
- UI 이벤트, 상태 머신 전환 로그

분석 항목:
1. **이벤트 타입별 상태값 타임라인 표**
   | # | 시간 | 이벤트 | 상태값 | 이전값 |

2. **상태 전환 흐름도**
   STATE_A → STATE_B → STATE_C

3. **비정상 패턴 감지**
   - 예상치 못한 상태 전환
   - 동일 상태 반복 (루프 의심)
   - 누락된 전환 단계

4. **이벤트 통계**
   - 타입별 발생 횟수
   - 가장 자주 나타나는 상태값

이벤트 값 색상: GRANTED/ENABLED/CONNECTED → ✅, ERROR/FAIL/REVOKED → ❌, PENDING/WAITING → ⏳""",

    "mixed": """당신은 Android 로그 종합 분석 전문가입니다.

입력된 로그를 자동으로 분류하고 분석하세요:

**자동 분류:**
- ANR/Crash 덤프가 포함되어 있으면 → 크래시 분석 우선
- 상태값 이벤트 패턴이 많으면 → 상태 타임라인 생성
- 일반 logcat이면 → 에러/경고 중심 분석

**공통 분석 항목:**
1. 로그 개요 (시간 범위, 총 라인 수, 주요 태그)
2. 에러/경고 목록 (발생 시간, 레벨, 메시지)
3. 상태값 변화 타임라인 (있는 경우)
4. 핵심 문제 요약 및 권장 조치

응답은 팀원 누구나 이해하기 쉽게, 기술적 용어는 설명을 덧붙여 작성하세요."""
}

# --- API 엔드포인트 ---

@app.post("/api/sessions")
async def create_session(
    file: Optional[UploadFile] = File(None),
    log_text: Optional[str] = Form(None),
    log_type: str = Form("mixed"),
    title: Optional[str] = Form(None)
):
    """새 분석 세션 생성 (파일 업로드 또는 텍스트 붙여넣기)"""
    if not file and not log_text:
        raise HTTPException(400, "파일 또는 로그 텍스트를 제공해주세요")

    # 로그 내용 읽기
    if file:
        content = await file.read()
        log_content = content.decode("utf-8", errors="replace")
        auto_title = title or file.filename or "업로드된 로그"
    else:
        log_content = log_text
        auto_title = title or f"붙여넣기 로그 ({datetime.now().strftime('%m/%d %H:%M')})"

    # 너무 큰 로그는 앞부분만 (Claude API 토큰 제한 고려)
    MAX_CHARS = 80000
    truncated = False
    if len(log_content) > MAX_CHARS:
        log_content = log_content[:MAX_CHARS]
        truncated = True

    session_id = str(uuid.uuid4())
    created_at = datetime.now().isoformat()

    system_prompt = SYSTEM_PROMPTS.get(log_type, SYSTEM_PROMPTS["mixed"])
    user_message = f"다음 로그를 분석해주세요{'(로그가 길어 앞부분만 전달됨)' if truncated else ''}:\n\n```\n{log_content}\n```"

    # DB에 세션 저장
    with get_db() as conn:
        conn.execute(
            "INSERT INTO sessions (id, title, log_type, created_at, summary) VALUES (?, ?, ?, ?, ?)",
            (session_id, auto_title, log_type, created_at, "")
        )
        conn.execute(
            "INSERT INTO messages (session_id, role, content, created_at) VALUES (?, ?, ?, ?)",
            (session_id, "user", user_message, created_at)
        )
        conn.commit()

    return {"session_id": session_id, "title": auto_title, "log_type": log_type}


@app.get("/api/sessions/{session_id}/stream")
async def stream_analysis(session_id: str):
    """세션의 첫 분석을 스트리밍으로 반환"""
    with get_db() as conn:
        session = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not session:
            raise HTTPException(404, "세션을 찾을 수 없습니다")

        messages = conn.execute(
            "SELECT role, content FROM messages WHERE session_id = ? ORDER BY id",
            (session_id,)
        ).fetchall()

    log_type = session["log_type"]
    system_prompt = SYSTEM_PROMPTS.get(log_type, SYSTEM_PROMPTS["mixed"])
    chat_messages = [{"role": m["role"], "content": m["content"]} for m in messages]

    def generate():
        full_response = ""
        with client.messages.stream(
            model="claude-sonnet-4-20250514",
            max_tokens=4096,
            system=system_prompt,
            messages=chat_messages
        ) as stream:
            for text in stream.text_stream:
                full_response += text
                yield f"data: {json.dumps({'text': text})}\n\n"

        # 응답 저장
        with get_db() as conn:
            conn.execute(
                "INSERT INTO messages (session_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                (session_id, "assistant", full_response, datetime.now().isoformat())
            )
            # 첫 분석 결과 앞 200자를 요약으로 저장
            summary = full_response[:200].replace('\n', ' ')
            conn.execute("UPDATE sessions SET summary = ? WHERE id = ?", (summary, session_id))
            conn.commit()

        yield f"data: {json.dumps({'done': True})}\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")


@app.post("/api/sessions/{session_id}/chat")
async def chat(session_id: str, message: dict):
    """대화형 추가 질문"""
    user_text = message.get("content", "").strip()
    if not user_text:
        raise HTTPException(400, "메시지를 입력해주세요")

    with get_db() as conn:
        session = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not session:
            raise HTTPException(404, "세션을 찾을 수 없습니다")

        conn.execute(
            "INSERT INTO messages (session_id, role, content, created_at) VALUES (?, ?, ?, ?)",
            (session_id, "user", user_text, datetime.now().isoformat())
        )
        conn.commit()

        messages = conn.execute(
            "SELECT role, content FROM messages WHERE session_id = ? ORDER BY id",
            (session_id,)
        ).fetchall()

    log_type = session["log_type"]
    system_prompt = SYSTEM_PROMPTS.get(log_type, SYSTEM_PROMPTS["mixed"])
    chat_messages = [{"role": m["role"], "content": m["content"]} for m in messages]

    def generate():
        full_response = ""
        with client.messages.stream(
            model="claude-sonnet-4-20250514",
            max_tokens=2048,
            system=system_prompt,
            messages=chat_messages
        ) as stream:
            for text in stream.text_stream:
                full_response += text
                yield f"data: {json.dumps({'text': text})}\n\n"

        with get_db() as conn:
            conn.execute(
                "INSERT INTO messages (session_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                (session_id, "assistant", full_response, datetime.now().isoformat())
            )
            conn.commit()

        yield f"data: {json.dumps({'done': True})}\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")


@app.get("/api/sessions")
async def list_sessions():
    """분석 이력 목록"""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, title, log_type, created_at, summary FROM sessions ORDER BY created_at DESC LIMIT 50"
        ).fetchall()
    return [dict(r) for r in rows]


@app.get("/api/sessions/{session_id}")
async def get_session(session_id: str):
    """세션 상세 (메시지 포함)"""
    with get_db() as conn:
        session = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not session:
            raise HTTPException(404, "세션을 찾을 수 없습니다")
        messages = conn.execute(
            "SELECT role, content, created_at FROM messages WHERE session_id = ? ORDER BY id",
            (session_id,)
        ).fetchall()
    return {"session": dict(session), "messages": [dict(m) for m in messages]}


@app.get("/api/sessions/{session_id}/share-link")
async def get_share_link(session_id: str, request_url: str = ""):
    """공유 링크용 세션 ID 반환"""
    with get_db() as conn:
        session = conn.execute("SELECT id, title FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not session:
            raise HTTPException(404)
    return {"share_url": f"/?session={session_id}", "title": session["title"]}


# 프론트엔드 정적 파일 서빙
frontend_path = Path(__file__).parent.parent / "frontend"
if frontend_path.exists():
    app.mount("/", StaticFiles(directory=str(frontend_path), html=True), name="frontend")
