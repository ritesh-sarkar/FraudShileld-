@echo off
setlocal
cd /d "D:\CloudCamp\fraudshield"
if not exist "node_modules" (
  echo [ERROR] node_modules not found. Run npm install once before starting the frontend.
  exit /b 1
)
set "NEXT_PUBLIC_API_URL=http://127.0.0.1:8000"
set "NEXT_PUBLIC_API_MODE=backend"
set "NEXT_PUBLIC_FRAUDSHIELD_WRITE_TOKEN=fraudshield-demo-local"
npm run dev -- --hostname 127.0.0.1 --port 3000
