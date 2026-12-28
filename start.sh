#!/usr/bin/env bash
# Arena Zero: one command to install everything and start the backend + frontend (macOS/Linux).
# Usage (from the arena-zero folder):  bash start.sh      Stop with Ctrl+C.
set -e
cd "$(dirname "$0")"

command -v python3 >/dev/null || { echo "Python 3.11+ is not installed: get it from https://www.python.org/downloads/"; exit 1; }
command -v npm >/dev/null || { echo "Node.js 20+ is not installed: get it from https://nodejs.org/"; exit 1; }
[ -f .env ] || echo "Note: no .env found, so the AI agent runs in mock mode (that's fine)."

echo "==> Backend: setting up Python (first run takes a minute)"
cd backend
[ -d .venv ] || python3 -m venv .venv
source .venv/bin/activate
pip install -q -r requirements-dev.txt
uvicorn app.main:app --port 8000 > ../backend.log 2>&1 &
BACKEND=$!
cd ..

echo "==> Frontend: installing packages (first run takes a minute or two)"
cd frontend
[ -f .env.local ] || cp .env.example .env.local
[ -d node_modules ] || npm install --no-audit --no-fund
npm run dev > ../frontend.log 2>&1 &
FRONTEND=$!
cd ..

cleanup() { echo; echo "Stopping..."; kill $BACKEND $FRONTEND 2>/dev/null; wait 2>/dev/null; }
trap cleanup EXIT INT TERM

echo "==> Waiting for the app to start"
for _ in $(seq 1 90); do
  if curl -s -o /dev/null http://localhost:3000 && curl -s -o /dev/null http://localhost:8000/health; then
    echo
    echo "  Arena Zero is running:  http://localhost:3000"
    echo "  (logs: backend.log, frontend.log)   Press Ctrl+C to stop."
    if command -v open >/dev/null; then open http://localhost:3000 >/dev/null 2>&1 || true; fi
    wait
    exit 0
  fi
  sleep 1
done
echo "It didn't start within 90 seconds. Look at backend.log and frontend.log for the error."
exit 1
