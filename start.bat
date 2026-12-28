@echo off
REM Arena Zero: one command to install everything and start the backend + frontend (Windows).
REM Usage (from the arena-zero folder):  .\start.bat     Close the two new windows to stop.
cd /d "%~dp0"

set "PY=python"
where py >nul 2>nul && set "PY=py -3"
where npm >nul 2>nul || (echo Node.js 20+ is not installed: get it from https://nodejs.org/ & pause & exit /b 1)
if not exist .env echo Note: no .env found, so the AI agent runs in mock mode (that is fine).

echo ==^> Backend: setting up Python (first run takes a minute)
cd backend
if not exist .venv %PY% -m venv .venv
if not exist .venv (echo Python 3.11+ is not installed: get it from https://www.python.org/downloads/ & pause & exit /b 1)
call .venv\Scripts\activate.bat
pip install -q -r requirements-dev.txt
start "Arena Zero backend" cmd /k ".venv\Scripts\activate.bat && uvicorn app.main:app --port 8000"
cd ..

echo ==^> Frontend: installing packages (first run takes a minute or two)
cd frontend
if not exist .env.local copy .env.example .env.local >nul
if not exist node_modules call npm install --no-audit --no-fund
start "Arena Zero frontend" cmd /k "npm run dev"
cd ..

echo ==^> Waiting for the app to start, then opening http://localhost:3000
timeout /t 15 /nobreak >nul
start http://localhost:3000
echo Arena Zero is running. Close the "Arena Zero backend" and "Arena Zero frontend" windows to stop.
