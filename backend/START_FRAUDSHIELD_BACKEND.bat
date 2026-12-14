@echo off
setlocal
cd /d "D:\CloudCamp\fraudshield\backend"
if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] Python virtual environment not found at D:\CloudCamp\fraudshield\backend\.venv
  exit /b 1
)
set "FRAUDSHIELD_TRUSTED_REPLAY_CONTEXT_FILE=%CD%\training_outputs\replay_contexts\replay_seed11_36419.json"
set "FRAUDSHIELD_WRITE_TOKEN=fraudshield-demo-local"
".venv\Scripts\python.exe" -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
