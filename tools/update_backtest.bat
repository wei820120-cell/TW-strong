@echo off
rem Download missing TAIFEX days, then open the backtest page locally. No Claude usage needed.
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0.."
echo [1/2] Downloading missing days from TAIFEX ...
py tools\taifex_daily.py --catch-up
echo.
echo [2/2] Backtest page: http://localhost:8800   (close this window to stop)
start "" http://localhost:8800
py -m http.server 8800 --bind 127.0.0.1 --directory site
