# Android Log Analyzer

팀 내부용 Android 로그 AI 분석 웹 도구.  
Claude API 기반 · 사내 서버 배포 · 팀원 계정 불필요.

---

## 빠른 시작

```bash
# 1. API 키 설정
export ANTHROPIC_API_KEY="sk-ant-..."

# 2. 실행
chmod +x start.sh
./start.sh

# 3. 브라우저에서 접속
# http://localhost:8000  (또는 사내 서버 IP)
```

---

## 주요 기능

| 기능 | 설명 |
|------|------|
| 파일 업로드 | .txt .log 파일 드래그&드롭 또는 클릭 업로드 |
| 텍스트 붙여넣기 | 로그 직접 붙여넣기 지원 |
| 로그 종류 선택 | Logcat / ANR·Crash / 상태값 이벤트 / 자동감지 |
| AI 분석 | 에러, 상태 전환, 이상 패턴 자동 분석 |
| 대화형 질문 | 분석 결과에 추가 질문 가능 |
| 이력 저장 | SQLite에 모든 분석 저장, 사이드바에서 재조회 |
| 공유 링크 | 분석 결과 URL로 팀원과 공유 |

---

## 디렉토리 구조

```
log-analyzer/
├── backend/
│   └── main.py          # FastAPI 서버 (API 엔드포인트 + Claude 호출)
├── frontend/
│   └── index.html       # 단일 파일 SPA (드래그앤드롭 UI + 채팅)
├── data/
│   └── history.db       # SQLite (자동 생성)
├── requirements.txt
├── start.sh
└── README.md
```

---

## 로그 종류별 분석 전략

| 종류 | 분석 포인트 |
|------|-------------|
| **Logcat** | 에러/경고 추출, 상태 이벤트 타임라인, 이상 패턴 |
| **ANR/Crash** | 메인스레드 블로킹 원인, 스택 트레이스, 데드락 |
| **상태값 이벤트** | onXxxChanged 타임라인, 상태 전환 흐름, 루프 감지 |
| **자동감지** | 로그 내용 보고 종류 판단 후 복합 분석 |

---

## 사내 서버 배포 방법

### Nginx 리버스 프록시 설정 예시

```nginx
server {
    listen 80;
    server_name log-analyzer.internal;  # 사내 도메인

    client_max_body_size 10M;  # 대용량 로그 파일 허용

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_buffering off;  # SSE 스트리밍에 필수
        proxy_cache off;
        proxy_read_timeout 300s;
    }
}
```

### systemd 서비스로 상시 실행

```ini
# /etc/systemd/system/log-analyzer.service
[Unit]
Description=Android Log Analyzer
After=network.target

[Service]
User=ubuntu
WorkingDirectory=/opt/log-analyzer
Environment=ANTHROPIC_API_KEY=sk-ant-...
ExecStart=/opt/log-analyzer/venv/bin/uvicorn backend.main:app --host 0.0.0.0 --port 8000
Restart=always

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable log-analyzer
sudo systemctl start log-analyzer
```

---

## API 엔드포인트

| Method | Path | 설명 |
|--------|------|------|
| POST | `/api/sessions` | 새 분석 세션 생성 (파일/텍스트) |
| GET | `/api/sessions` | 분석 이력 목록 |
| GET | `/api/sessions/{id}` | 세션 상세 + 메시지 |
| GET | `/api/sessions/{id}/stream` | 첫 분석 SSE 스트리밍 |
| POST | `/api/sessions/{id}/chat` | 추가 질문 SSE 스트리밍 |
| GET | `/api/sessions/{id}/share-link` | 공유 링크 생성 |

---

## 확장 포인트

- **인증**: Nginx에서 Basic Auth 또는 내부 SSO 연동
- **로그 용량 제한**: `main.py`의 `MAX_CHARS` 값 조정 (현재 80,000자)
- **모델 변경**: `main.py`의 `model="claude-sonnet-4-20250514"` 수정
- **시스템 프롬프트 커스텀**: `SYSTEM_PROMPTS` 딕셔너리에서 로그 종류별 수정
- **Slack 알림**: 분석 완료 시 Webhook 호출 코드 추가 가능
