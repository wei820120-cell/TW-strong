@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
echo 即時看盤伺服器啟動中。請保持這個視窗開著，關掉就會停。
echo 使用前請先確認：XQ 已登入、xq報價 活頁簿已開在 Excel 並在最上層。
start "" cmd /c "timeout /t 3 >nul & start http://localhost:8765"
py server.py --price C2 --high D2 --low E2
echo.
echo 伺服器已停止或發生錯誤，請把上面的文字截圖給 Claude。
pause
