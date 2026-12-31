# 台股情報中心（dashboard）

把台海期權（台指期／小台／微台／加權指數）、進出場、新聞組、研究組、選股組放在同一個有選單的頁面。
頁面是 Claude Artifact（私人網址）；這個資料夾放它的原始碼和每日更新用的腳本。

## 檔案

| 檔案 | 用途 |
|---|---|
| `index.html` | 頁面本體（Artifact 用的 HTML 片段，沒有 `<html>`／`<body>`；`fetch('data/xxx.json')` 讀資料） |
| `build_data.py` | 把 Market- main 與台海期權資料分支的存檔整理成 `data/*.json`（唯讀；各組資料各自失敗，不互相拖累） |
| `refresh.py` | 每日更新入口：fetch → 攤快照 → `build_data.py` → 自我檢查 → 印出要發布的檔案 |
| `volume_fetch.py` | 抓證交所／櫃買最近一個交易日的全部個股成交股數、成交金額 → `volume/<日期>.json`（只用標準函式庫；由 GitHub Actions 跑，雲端工作階段連不到那兩個網站） |
| `volume/` | `volume_fetch.py` 的輸出：`{"date":…, "rows": {代號: [張, 億]}}`；進版控、保留最新 60 個日期，由 workflow 推回開發分支 |
| `../.github/workflows/volume-day.yml` | 在 GitHub 上跑 `volume_fetch.py`：`workflow_dispatch`（`refresh.py` 觸發）＋只有改 workflow／腳本時的 push；**沒有排程**（排程要放在預設分支才會跑，這裡刻意不放）；不需要 Secret、不推播 |
| `dev/make_test.py`、`dev/t1–t5.js` | 本機測試：把 `index.html` 包成完整網頁；Playwright 煙霧測試 |
| `dev/test_volume_fetch.py`、`dev/test_volume_fill.py` | 成交量的單元測試（不連網、不碰 GitHub）：`python3 dashboard/dev/test_volume_fetch.py`、`python3 dashboard/dev/test_volume_fill.py` |
| `meeting_check.py` | 「每日會議」頁資料（`data/meeting.json`）的格式與禁用內容檢查（email、私人網址、UUID、工作階段 id；欄位字數上限）；發布前跑：`python3 dashboard/meeting_check.py <路徑>`，印 `MEETING OK` 才發布 |
| `dev/t5.js`、`dev/meeting_fixture.json`、`dev/test_meeting_check.py` | 每日會議頁的 Playwright 測試（用假資料 `meeting_fixture.json`，靠攔截請求餵給頁面）與資料檢查的單元測試：`python3 dashboard/dev/test_meeting_check.py` |
| `data/`、`_snap/`、`test.html` | 產生物（不進版控） |

## 每日更新

排程（台北每天晚上）叫 Claude 做三件事：

1. `python3 dashboard/refresh.py`（Market- 複本預設找 `/home/user/market-`，其次 `/home/user/-`，也可用 `DASH_MKT_REPO` 或 `--mkt-repo` 指定）：只做唯讀的 `git fetch`（Market- `main`、TW-strong 資料分支 `claude/cool-hamilton-caqjaw`），不推任何 repo、不連別的網站、不推播。唯一的例外是成交量：TW-strong 開發分支上有 `volume-day` workflow 的話，會用 `gh api` 觸發它一次（它在 GitHub 上抓成交量、推回同一個分支），等它跑完再 fetch；沒有 workflow、`gh` 不能用、觸發失敗、逾時都只是一則 NOTE，不擋更新（`--no-volume-fill` 可關掉）。
2. 看輸出：`REFRESH OK`／`PARTIAL` 才發布；`FAILED` 就不發布（頁面維持上一次的內容）。
3. 用 Artifact 工具把 `index.html` 與 `data/*.json` 發布到同一個網址（`PUBLISH_*` 那幾行就是參數；`PARTIAL` 時只傳通過檢查的檔案，沒傳的沿用舊檔）。容器重啟後舊的 `Artifact` 工具換成 `mcp__claude-artifacts__*`：先 `get_artifact` 取 `slug`／`base_version`，`list_files` 看現有檔案，再用 `publish_files` 傳 `data/*.json`；`index.html` 有改動時用 `edit_version`（線上那份是標準外框＋本檔＋換行＋`</body></html>`，用 `edit_version` 改最不會蓋掉別人的修改）。

## 每日會議頁（使用者 2026-12-31 要求）

側邊選單最後一項「每日會議」（手機底部分頁列變 6 欄）。內容是統籌（金融商品工作階段）每天向各組收集想法後整理的會議紀錄：**當天會議**（統籌開場白、今天的重點、各組發言大意、等使用者處理的事、統籌筆記）與**想法板**（各組提過的想法與進度，跨天累積，可篩進行中／已完成暫緩）。

- 資料是 `data/meeting.json`，格式見 `meeting_check.py` 開頭的說明；頁面讀不到這個檔（還沒開過會）就顯示空狀態，不當錯誤。
- **這個檔不進版控**：會議紀錄含使用者的待決事項與各組內部討論，只放私人 Artifact（用 Artifact 工具發布成 `data/meeting.json`）；工作副本放在工作階段的暫存資料夾。TW-strong 是公開 repo，不要把會議紀錄、私人頁面網址放進來；學習組的課程內容只留結論，不留原文。
- 每天流程：台北 18:21 統籌向各組發徵集訊息 → 各組回覆（一至三句白話，19:10 前）→ 19:23 每日更新時統籌整理成 `meeting.json`、跑 `meeting_check.py`、跟其他資料檔一起發布（`PUBLISH_FILES` 之外多一個 `data/meeting.json`）。保留最近 30 天會議，想法板留到結案後一段時間再移除。
- 各組的話一律是**大意轉述**，不是逐字稿；沒回覆的組顯示「還沒回覆」，不編造。

## 資料窗

- 研究／選股／新聞／進出場卡片：近 30 天
- 期貨 K 棒與微台計畫帳：近 90 天
- 微台計畫帳累計卡片**只算日盤**（`session == "day"`，含補錄），跟 Market- 自己的日盤月結／年度績效表同一個口徑（41 場、+103,260 元、最大回落 −28,950 元，2026-12-30 核對過）。夜盤（夜盤策略N1）與 A1 一口版（影子，`day1`）是各自獨立的帳，系統從 2026-12-24 起就不加總，卡片也不能把它們加進來
- 期貨 K 棒／折線圖疊 5MA、20MA（使用者 2026-12-30 要求）：＝最近 5、20 根 K 棒收盤價的簡單平均；日K 是 5、20 個交易日（頭 19 天沒有 20MA）；盤中 1／5／15／30／60 分圖會接續前一個交易日、同盤別、同週期的 K 棒往前補，所以開盤第一根就有值，補不到的（例如夜盤只有少數幾天有資料）要湊滿根數才開始畫。滑過去的數字列與表格檢視都有這兩欄；顏色變數 `--ma5`／`--ma20`（淺色、深色各一組）
- 選股組「今日強勢標的」表的「成交量(張)」「成交(億)」（使用者 2026-12-30 要求加當日成交量）：兩個來源，**報告優先、抓到的檔只補空的**。① 盤後報告第 0 節表格最後面同名的兩欄（Market- 產生器 `analysis/picks.py` 的 `add_volume_columns`；在 Market- 開發分支、還沒合併，合併後的報告才有；對應 `build_data.py` 的 `PICK_MAP`：`成交量(張)`→`vol`、`成交(億)`→`amt`）。② `volume/<日期>.json`（`volume_fetch.py` 在 GitHub 上抓的證交所／櫃買官方盤後行情，和盤後報告同一份來源；`build_data.py --vol` 同日期、同代號才補）。兩邊都沒有的列顯示「—」，不估、不湊（報告其他段落只有少數檔有成交金額，湊起來會讓同一欄時有時無）。`volume_fetch.py` 只抓「最近一個交易日」，所以有數字的日子從第一次跑的那天算起，更早的日期目前沒有補（要補得另外寫，改用有日期參數的歷史行情端點）。單位：張＝成交股數÷1000 四捨五入、億＝成交金額÷1e8 取 2 位。欄位可點欄名排序，缺值排最後。`meta.json` 的 `vol` 記最近 5 個有報告的日子「有成交量的檔數／總檔數」，`refresh.py` 印成 NOTE
- 選股組「今日強勢標的」表的「出現次數」「3天內」「5天內」「10天內」「20天內」，以及「重複出現」檢視頁籤旁的天數下拉選單 3／5／10／20／30（使用者 2026-12-31 要求，3 天是當天稍後加的；天數集中在 `index.html` `pagePicks` 的 `SPANS`、`WINS` 兩個常數；「重複出現」檢視一開始做成三個固定欄位，使用者當天改要下拉選單，三欄已拿掉）：**全部在瀏覽器端用 `picks.json` 算，沒有動資料檔和 `build_data.py`**，每天更新資料後自動跟著刷新。出現次數＝這一檔到所選那一天為止、資料窗（近 30 天）內出現在「今日強勢標的」名單的**交易日**數，同一天只算一次；3／5／10／20 天內＝其中最近 3／5／10／20 個交易日（含所選那天）出現幾天，只有出現次數 ≥ 2 的才顯示，其餘顯示「—」、排序排最後。算的是「出現幾天」，不是漲幅（漲幅是既有的「近5日%」）。選較早的日子時，往前只算到資料最早那天。休市日系統也會重跑一份報告（內容是前一個交易日的行情），那一份併進前一個交易日、不另算一天：落在週六日，或跟前一份重疊 ≥ 3 檔而且重疊檔的漲跌% 有八成以上完全相同就算（2026-12-31 核對：2026-12-12 週六、2026-12-25 國定假日各判定一次，22 個報告日＝20 個交易日；判斷寫在 `index.html` 的 `pagePicks`，不是 `build_data.py`）。「重複出現」檢視用同一套交易日算法：下拉選單選最近 3／5／10／20／30 個交易日（30＝資料窗全部；頁籤文字跟著變成「近 N 天重複出現」，選擇記在瀏覽器的 localStorage `twc:pk`，舊值或不合法的值退回 30），列出這段期間出現 ≥ 2 天的標的，出現天數、平均分數、最大單日漲幅、最近一次、出現日期都只算這段期間；同一交易日有兩份報告（休市日重跑）時只取一筆（平均分數＝這段期間每個交易日分數的平均）；欄名可點排序、最多列前 80 檔。說明文字（`HINT`）也依檢視切換。
- 加權指數：近 90 天，只有每日收盤＋均線＋成交金額（系統沒有盤中資料）
- 日期一律用台北今天往回算；來源檔名不寫死年份
- 研究組頁的日期＝題材「第一次研究」的那天：取研究庫 `.md` 檔名開頭日期的最小值（題材被更新時會多一份新日期的檔、`index.json` 的日期會跳到更新那天，不能直接拿來用；檔名清單由 `refresh.py` 存成 `_snap/mkt/research/_files.txt`）

## 已知限制

- 頁面讀的是存檔，不是即時報價；盤中不會跳動。
- 台指期／小台／微台共用同一條近月價格序列（只有每點金額不同：200／50／10）。
- 期貨 K 棒：台海期權資料分支有的日子是期交所逐筆（20 秒取樣）；其餘日子是 Market- 的輪詢報價（較稀疏），夜盤只有少數幾天。
- 來源 repo 的報告格式若改版，`build_data.py` 的表格解析可能需要跟著改（`refresh.py` 會用最低筆數擋掉明顯壞掉的結果）。
