#!/bin/bash
# Android Log Analyzer - 실행 스크립트

# 1. 환경변수 확인
if [ -z "$ANTHROPIC_API_KEY" ]; then
  echo "⚠️  ANTHROPIC_API_KEY 환경변수를 설정해주세요"
  echo "   export ANTHROPIC_API_KEY='sk-ant-...'"
  exit 1
fi

# 2. 의존성 설치 (최초 1회)
if [ ! -d "venv" ]; then
  echo "📦 가상환경 생성 및 패키지 설치 중..."
  python3 -m venv venv
  source venv/bin/activate
  pip install -r requirements.txt
else
  source venv/bin/activate
fi

# 3. 서버 실행
echo "✅ 서버 시작: http://localhost:8000"
cd backend
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
