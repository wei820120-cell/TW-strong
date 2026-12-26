@echo off
chcp 65001 >nul
rem 在你自己的電腦抓 YouTube 逐字稿（雲端和 GitHub Actions 被 YouTube 擋掉時用）。需要已安裝 Python 3 與 git。
rem 用法：雙擊，或在命令列加參數：run_on_pc.bat --extra "https://www.youtube.com/watch?v=xxxxxxxxxxx"
cd /d "%~dp0.."
python -m pip install --quiet --upgrade yt-dlp youtube-transcript-api
python -m yt_learn fetch %*
python -m yt_learn mine
echo.
echo 逐字稿在 yt_learn\data\transcripts 。要讓 Claude 看到，請推上開發分支：
echo     git add yt_learn/data
echo     git commit -m "yt_learn: 新增逐字稿"
echo     git push
pause
