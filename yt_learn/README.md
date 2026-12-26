# yt_learn — YouTube 影片資料學習專案（給台海期權用）

目的：把使用者指定的 YouTube 影片（台指期／選擇權教學、盤勢解說…）轉成**逐字稿 → 可驗證的策略卡 → 用台海期權的微台逐筆資料回測 → 報告**。
只讀、只回測：不下單、不改上線設定、不合併到 main。策略要上線，必須先在這裡回測過，再由使用者明確說「合併」才動。

## 流程

```
sources.txt（要學的影片）
   │  python -m yt_learn fetch      ← 要連 YouTube：在 GitHub Actions 或你的電腦跑（雲端工作階段連不到 youtube.com）
   ▼
data/transcripts/<影片ID>.json／.txt（逐字稿，帶時間戳）
   │  python -m yt_learn mine       ← 不連網：關鍵字統計 + 停損／均線／口數…等「參數線索」
   ▼
data/mined/<影片ID>.json
   │  人（或 Claude）讀 .txt，把「可驗證」的說法寫成策略卡（附原句＋時間戳）
   ▼
cards/*.json
   │  python -m yt_learn backtest   ← 不連網：台海期權資料分支的微台逐筆檔（日盤 35 場＋夜盤 35 場可用）
   ▼
reports/cards.md、cards.json（成績、分段、成本壓力、市場漂移檢查、判定等級）
```

## 怎麼用

**1. 加影片**：把連結加進 `sources.txt`（一行一個，「｜」後面可寫備註）並推上去。分支名是 `claude/**` 的話，GitHub Actions 的 `yt-learn` 會自動去抓還沒有逐字稿的影片、推回同一個分支。也可以到 GitHub → Actions → yt-learn → Run workflow 直接貼連結。

**2. 逐字稿三條路**（YouTube 常擋資料中心 IP，Actions 失敗時換下一條；Actions 的結果會寫在該次執行的摘要）：
- (a) Actions：上面那個。
- (b) 你的電腦：雙擊 `run_on_pc.bat`（要有 Python 與 git），再把 `yt_learn/data` 推上去。
- (c) 手貼：影片下方「顯示轉錄稿」→ 全選複製 → 存成 txt → `python -m yt_learn import 檔案.txt --url 影片連結 --title 標題`（也吃 .srt／.vtt／.json3）。

**3. 寫策略卡**（`cards/<id>.json`）：讀 `data/transcripts/<ID>.txt`（`data/mined/<ID>.json` 有關鍵字與參數線索，自動字幕的數字常聽錯，一律回頭看原句）。格式（`python -m yt_learn validate` 會檢查；`python -m yt_learn families` 列出可用的規則家族與參數）：

```json
{
  "id": "yt-7RZ9Ctot5No-orb15",
  "origin": "video",
  "title": "開盤 15 分鐘區間突破順勢",
  "video": {"id": "7RZ9Ctot5No", "title": "影片標題", "channel": "頻道"},
  "claim": "影片說：開盤 15 分鐘的高低點當區間，突破就順勢進場，停損設 30 點。",
  "claimed_edge": "影片宣稱的績效（原話；沒有就留空，標示為未驗證）",
  "quotes": [{"t": 754, "text": "逐字稿原句"}],
  "testable": true,
  "why_not_testable": "",
  "rule": {"family": "orb", "params": {"range_min": 15}, "exits": {"bar_min": 5, "stop_pct": 0.15}, "session": "day"},
  "translation_notes": "影片講 30 點是在指數約 20,000 時；樣本期間約 40,000，換成 0.15%。",
  "frozen_at": "2026-12-26",
  "status": "idea",
  "notes": ""
}
```
不能用資料回測的（選擇權結構、籌碼、新聞面…）也要記成卡：`testable: false` 並寫 `why_not_testable`（例如「沒有選擇權報價資料」）。**參數在看結果前就要定好**（`frozen_at` 是凍結日，之後新進的資料才算前瞻驗證）；不准看了成績再改參數。

**4. 回測**：`python -m yt_learn data sync`（把資料分支 `claude/cool-hamilton-caqjaw` 的 `history/` 抽到 `.cache/`，只用 git）→ `python -m yt_learn backtest`（只測 `cards/`）；`--set baseline` 測基準線；`--set all` 都測。報告在 `reports/`。

## 回測怎麼算（先寫死再看結果）

- 資料：微台近月、日盤 08:45–13:45、夜盤 15:00–05:00，每 20 秒取樣；沒有成交量、沒有選擇權。排除缺口 > 120 秒的場次（例如 2026-11-24 漲停鎖死）。
- 成交：K 棒收完才決定、下一根開盤成交；停損／停利是掛單，同一根都碰到算停損先；跳空越過停損價用開盤價成交。成本沿用回測台引擎：每點 10 元、手續費每口單邊 20 元、期交稅十萬分之二、滑價每次 1 點（停損再加 1 點）。固定 1 口。
- 判定（門檻在 `protocol.json`）：`淘汰`（交易夠多但賠錢）、`樣本不足`（交易 < 30 筆或 < 20 場，最常見）、`觀察`（賺錢但有穩健性檢查沒過）、`待前瞻`（回測的檢查全過，但凍結日之後的新資料還不夠 10 場）、`候選`（前瞻淨損益為正）。
- 穩健性檢查：PF ≥ 1.2、每日平均損益 90% 重抽樣區間下限 > 0、前 60%／後 40% 的場次都賺、滑價再加 2 點仍賺、參數 0.5 倍／2 倍至少一半仍賺、**贏過「同樣進出時間單向持有（較好的方向）」**（這段樣本是單邊下跌，偏空的規則容易只是在賺市場漂移）。
- 累計試過幾組不同規則會記在 `reports/tested_log.json` 並寫進報告：試越多組，越容易有一組只是剛好賺錢。
- **只靠過去資料，最高只能到「待前瞻」**；「候選」也只代表值得在回測台交叉驗證，不是證明有優勢、更不是上線許可。

## 第一次基準線（`reports/baseline.md`，教科書預設參數，不是任何影片的說法）

17 組常見規則（日盤：持有、開盤區間突破、均線交叉、布林、RSI、缺口、突破前高低；夜盤另 4 組），沒有任何一組到「候選」。日盤這段整體下跌：全部做空持有 +73,265 元、全部做多持有 −78,595 元，所以偏空的規則看起來都賺；最好的是布林 20／2 突破順勢（+37,688 元，判定「待前瞻」，贏過單向持有）。夜盤 4 組全部淘汰（和回測台的觀察一致：夜盤沒有優勢）。影片說法要超過這條基準線才有意義。

## 目錄

```
sources.txt          要學的影片清單
fetch.py importer.py 抓逐字稿／手貼匯入        captions.py 字幕解析（json3／vtt／srt／純文字）
mine.py              關鍵字與參數線索探勘       cards.py    策略卡格式檢查
market.py sim.py     行情載入、分 K、成交模擬    families.py 規則家族（orb、ma_cross、bollinger、rsi、gap、prev_hl、hold）
backtest.py report.py 評估與判定、報告          protocol.json 判定門檻
data/ cards/ baseline/ reports/ tests/       run_on_pc.bat
```
新增規則家族 = 在 `families.py` 的 `FAMILIES` 加一筆並補測試；`python -m pytest yt_learn/tests -q`。

## 規則（使用者定的）

- 上線前先回測；先回報、不推上線、不合併 main，除非使用者明確說「合併」。
- 不改雲端設定、排程、環境網路設定；不碰其他組（台海期權、進出場、選股組、研究組、新聞組）的程式與排程。
- 影片說法一律標「影片說法」，資料驗證過才算數；使用者的資料與設定屬私人，不送外部服務。
