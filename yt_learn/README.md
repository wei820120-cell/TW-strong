# yt_learn — YouTube 影片資料學習專案（給台海期權用）

目的：把使用者指定的 YouTube 影片（台指期／選擇權教學、盤勢解說…）轉成**逐字稿 → 可驗證的策略卡 → 用台海期權的微台逐筆資料回測 → 報告**。
只讀、只回測：不下單、不改上線設定、不合併到 main。策略要上線，必須先在這裡回測過，再由使用者明確說「合併」才動。

> 狀態：建置中（由「金融商品」工作階段持續補完，完成後把下面的清單打勾；學習組接手後請先看 `git log -- yt_learn`）。

## 流程

```
sources.txt（要學的影片）
   │  python -m yt_learn fetch      ← 要連 YouTube：在 GitHub Actions 或使用者電腦跑（雲端工作階段連不到 youtube.com）
   ▼
data/transcripts/<影片ID>.json／.txt（逐字稿，帶時間戳）
   │  python -m yt_learn mine       ← 不連網：關鍵字統計 + 停損／均線／口數…等「參數線索」
   ▼
data/mined/<影片ID>.json
   │  人（或 Claude）讀逐字稿，把「可驗證」的規則寫成策略卡
   ▼
cards/*.json（策略卡：影片說了什麼＋原句＋時間戳＋可回測的規則 rule）
   │  python -m yt_learn backtest   ← 不連網：用台海期權資料分支的微台逐筆檔（日盤 36 天、夜盤 35 天）
   ▼
reports/*.md、reports/results.json（成績、分段穩定度、成本敏感度、市場漂移檢查、判定等級）
```

## 進度

- [x] 影片清單解析（`sources.py`）
- [x] 字幕解析：yt-dlp json3／vtt／srt／手貼純文字（`captions.py`）
- [ ] 抓逐字稿（`fetch.py`）＋ Actions workflow（`.github/workflows/yt-learn.yml`）＋ 手貼匯入（`importer.py`）
- [ ] 關鍵字與參數線索探勘（`mine.py`）
- [ ] 策略卡格式與檢查（`cards.py`）
- [ ] 行情載入與分 K（`market.py`）、回測模擬器（`sim.py`）、策略族（`families.py`）
- [ ] 評估與判定（`backtest.py`）、報告（`report.py`）、命令列（`__main__.py`）
- [ ] 基準線報告（教科書預設參數，不是影片來源，只當比較用）
