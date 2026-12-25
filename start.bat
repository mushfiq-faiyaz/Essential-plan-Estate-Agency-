@echo off
cd /d "%~dp0"
title Maple Key Estates AI Chat Server

echo Starting chat server on http://127.0.0.1:8000 ...
echo The chat page will open automatically in your browser.
echo Press Ctrl+C or close this window to stop the server.
echo.

start /b "" powershell -NoProfile -WindowStyle Hidden -Command "for ($i = 0; $i -lt 60; $i++) { try { $r = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/health' -UseBasicParsing -TimeoutSec 1; if ($r.StatusCode -eq 200) { Start-Process 'http://127.0.0.1:8000'; break } } catch {} Start-Sleep -Milliseconds 500 }"

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m uvicorn api:app --host 127.0.0.1 --port 8000
) else (
    uvicorn api:app --host 127.0.0.1 --port 8000
)

pause
