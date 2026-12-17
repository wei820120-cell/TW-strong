@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
echo Live viewer starting (day + night). Keep this window open.
echo Before use: XQ logged in, xq workbook open in Excel and on top (row 2 = day, row 3 = night).
start "" cmd /c "timeout /t 3 >nul & start http://localhost:8765"
py server.py --price C2 --high D2 --low E2 --night-price C3 --night-high D3 --night-low E3
echo.
echo Server stopped or error. Screenshot this window for Claude.
pause
