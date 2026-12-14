@echo off
setlocal
start "FraudShield Backend" cmd /k "D:\CloudCamp\fraudshield\backend\START_FRAUDSHIELD_BACKEND.bat"
timeout /t 8 /nobreak >nul
start "FraudShield Frontend" cmd /k "D:\CloudCamp\fraudshield\START_FRAUDSHIELD_FRONTEND.bat"
start "" "http://127.0.0.1:3000/dashboard"
