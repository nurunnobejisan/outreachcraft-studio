#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
  echo "[OutreachCraft] Creating Python virtual environment..."
  python3 -m venv .venv
fi

source .venv/bin/activate

echo "[OutreachCraft] Ensuring dependencies are installed..."
pip install -q -r requirements.txt

if [ ! -f ".env" ] && [ -f ".env.example" ]; then
  cp .env.example .env
  echo "[OutreachCraft] Created .env from .env.example"
fi

echo "[OutreachCraft] Starting FastAPI server at http://127.0.0.1:8000 ..."
exec uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
