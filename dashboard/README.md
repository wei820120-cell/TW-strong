# 台股情報中心（dashboard）

把台海期權（台指期／小台／微台／加權指數）、進出場、新聞組、研究組、選股組放在同一個有選單的頁面。
頁面是 Claude Artifact（私人網址）；這個資料夾放它的原始碼和每日更新用的腳本。

## 檔案

| 檔案 | 用途 |
|---|---|
| `index.html` | 頁面本體（Artifact 用的 HTML 片段，沒有 `<html>`／`<body>`；`fetch('data/xxx.json')` 讀資料） |
| `build_data.py` | 把 Market- main 與台海期權資料分支的存檔整理成 `data/*.json`（唯讀；各組資料各自失敗，不互相拖累） |
| `refresh.py` | 每日更新入口：fetch → 攤快照 → `build_data.py` → 自我檢查 → 印出要發布的檔案 |
| `dev/make_test.py`、`dev/t1–t4.js` | 本機測試：把 `index.html` 包成完整網頁；Playwright 煙霧測試 |
| `data/`、`_snap/`、`test.html` | 產生物（不進版控） |

## 每日更新

排程（台北每天晚上）叫 Claude 做三件事：

1. `python3 dashboard/refresh.py`（Market- 複本預設找 `/home/user/market-`，其次 `/home/user/-`，也可用 `DASH_MKT_REPO` 或 `--mkt-repo` 指定）：只做唯讀的 `git fetch`（Market- `main`、TW-strong 資料分支 `claude/cool-hamilton-caqjaw`），不推任何 repo、不連別的網站、不推播。
2. 看輸出：`REFRESH OK`／`PARTIAL` 才發布；`FAILED` 就不發布（頁面維持上一次的內容）。
3. 用 Artifact 工具把 `index.html` 與 `data/*.json` 發布到同一個網址（`PUBLISH_*` 那幾行就是參數；`PARTIAL` 時只傳通過檢查的檔案，沒傳的沿用舊檔）。容器重啟後舊的 `Artifact` 工具換成 `mcp__claude-artifacts__*`：先 `get_artifact` 取 `slug`／`base_version`，`list_files` 看現有檔案，再用 `publish_files` 傳 `data/*.json`；`index.html` 有改動時用 `edit_version`（線上那份是標準外框＋本檔＋換行＋`</body></html>`，用 `edit_version` 改最不會蓋掉別人的修改）。

## 資料窗

- 研究／選股／新聞／進出場卡片：近 30 天
- 期貨 K 棒與微台計畫帳：近 90 天
- 微台計畫帳累計卡片**只算日盤**（`session == "day"`，含補錄），跟 Market- 自己的日盤月結／年度績效表同一個口徑（41 場、+103,260 元、最大回落 −28,950 元，2026-12-30 核對過）。夜盤（夜盤策略N1）與 A1 一口版（影子，`day1`）是各自獨立的帳，系統從 2026-12-24 起就不加總，卡片也不能把它們加進來
- 期貨 K 棒／折線圖疊 5MA、20MA（使用者 2026-12-30 要求）：＝最近 5、20 根 K 棒收盤價的簡單平均；日K 是 5、20 個交易日（頭 19 天沒有 20MA）；盤中 1／5／15／30／60 分圖會接續前一個交易日、同盤別、同週期的 K 棒往前補，所以開盤第一根就有值，補不到的（例如夜盤只有少數幾天有資料）要湊滿根數才開始畫。滑過去的數字列與表格檢視都有這兩欄；顏色變數 `--ma5`／`--ma20`（淺色、深色各一組）
- 選股組「今日強勢標的」表的「成交量(張)」「成交(億)」（使用者 2026-12-30 要求加當日成交量）：讀盤後報告第 0 節表格最後面同名的兩欄（Market- 產生器 `analysis/picks.py` 的 `add_volume_columns`，來源是官方盤後行情；對應 `build_data.py` 的 `PICK_MAP`：`成交量(張)`→`vol`、`成交(億)`→`amt`）。**舊報告沒有這兩欄**，那幾天顯示「—」，不補、不估（報告其他段落只有少數檔有成交金額，湊起來會讓同一欄時有時無）。欄位可點欄名排序，缺值排最後
- 加權指數：近 90 天，只有每日收盤＋均線＋成交金額（系統沒有盤中資料）
- 日期一律用台北今天往回算；來源檔名不寫死年份
- 研究組頁的日期＝題材「第一次研究」的那天：取研究庫 `.md` 檔名開頭日期的最小值（題材被更新時會多一份新日期的檔、`index.json` 的日期會跳到更新那天，不能直接拿來用；檔名清單由 `refresh.py` 存成 `_snap/mkt/research/_files.txt`）

## 已知限制

- 頁面讀的是存檔，不是即時報價；盤中不會跳動。
- 台指期／小台／微台共用同一條近月價格序列（只有每點金額不同：200／50／10）。
- 期貨 K 棒：台海期權資料分支有的日子是期交所逐筆（20 秒取樣）；其餘日子是 Market- 的輪詢報價（較稀疏），夜盤只有少數幾天。
- 來源 repo 的報告格式若改版，`build_data.py` 的表格解析可能需要跟著改（`refresh.py` 會用最低筆數擋掉明顯壞掉的結果）。
