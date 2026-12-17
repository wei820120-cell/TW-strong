# 突破策略A 即時看盤（Windows + XQ）

在自己的電腦上跑一個小程式，把 XQ 的即時價格餵給「突破策略A」的引擎，
用瀏覽器看它此刻會怎麼進出、加碼、停損。**只看、不下單。**

資料流程：`XQ → Excel（即時報價）→ live/server.py → 瀏覽器 http://localhost:8765`

## 1. 準備（只做一次）

1. 安裝 Python 3.9 以上（https://www.python.org/downloads/ ，安裝時勾「Add python.exe to PATH」）。
2. 取得程式：把本 repo 的 `claude/cool-hamilton-caqjaw` 分支下載（或 `git clone`）到電腦，例如 `C:\TW-strong`。
3. 若要從 Excel 讀價：開「命令提示字元」執行
   ```
   pip install pywin32
   ```
   （只有 `--excel-*` 來源需要；試跑與 `/api/tick` 不用。）

## 2. 先用歷史資料試跑（不需要 XQ）

```
cd C:\TW-strong
py live\server.py --demo 2026-12-11 --speed 20
```

瀏覽器開 `http://localhost:8765`。畫面會以 20 倍速重播 12/11 當天，
應該看到 09:03 做空進場、後續加碼、13:10 減半、13:25 出場。確認畫面正常再接 XQ。

## 3. 接 XQ（已用實際畫面確認過公式）

1. XQ 開 `FITM*1.TF` 的「商品盤勢」頁 → 上方選單 **功能(F) → 輸出到Excel(D) → 報價精靈(Q)**。
2. 第一步商品選 `FITM*1.TF`（微型台指近月，會自動換月）；沒有就用 `FITM12` 這類「一般」合約（結算後要改選下個月）。
3. 第二步欄位依序加入 **成交、最高、最低**；選「儲存格只記錄單一欄位公式」＋「RTD 伺服器」→ 完成。
4. Excel 會出現一列：C2＝成交、D2＝最高、E2＝最低（公式像 `=RTD("xqrtd.rtdserverxqlite",,"FITM*1.TF-Low")`）。
5. 這份 Excel 與 XQ 都保持開著，且 Excel 是「作用中的活頁簿」，然後：
   ```
   py -m pip install pywin32
   py server.py --price C2 --high D2 --low E2
   ```
- XQ 若用系統管理員開，Excel、PowerShell 也要用系統管理員（權限等級要一致，否則讀不到）。
- 程式只收日盤 08:45–13:45 和夜盤 15:00–隔天 05:00 的報價，其餘時間開會沒畫面，屬正常。
- `--poll 5` 每 5 秒讀一次；多個活頁簿時加 `--excel-book 活頁簿2`。
- 這條路徑要等交易日盤中才能實際驗證。

### 3.5 夜盤（2026-12-17 起）

- 報價精靈的商品順序：第 1 個 `FITM*1`（微型台指近月（一般）＝日盤）、第 2 個 `FITMN*1`（微型台指近月＝夜盤），欄位一樣成交、最高、最低。
- Excel 裡日盤在第 2 列（C2、D2、E2），夜盤在第 3 列（C3、D3、E3，公式像 `=RTD("xqrtd.rtdserverxqlite",,"FITMN*1.TF-Low")`）。
- 啟動時多加夜盤的儲存格（`start_live.bat` 已經寫好）：
  ```
  py server.py --price C2 --high D2 --low E2 --night-price C3 --night-high D3 --night-low E3
  ```
- 一個程式整天不用關：05:00–15:00 看當天日盤、15:00 到隔天 05:00 自動換成夜盤（頁面標題、策略選單、圖表時間軸都會換），夜盤存成 `live\ticks\日期N.json`。
- 夜盤規則用「進 2 次版」：一晚最多進 2 次、加到 3 口起最後加碼價停損、振幅 ≥0.7%、15:15 起到 03:30 才進場、04:35 出一半、04:50 全出。右上可切換成「沿用日盤 A1（進 3 次）」對照。
- 夜盤沒有優勢的證據（35 個夜盤重播淨損益約 0，見「夜盤獨立回測台」），所以只當觀察，不要當成可以重壓的訊號。
- 夜盤先看重播：`py server.py --demo 2026-12-16N --speed 60`（歷史夜盤在 `history\night\`）。
- 電腦要整晚開著、不睡眠，XQ 和 Excel 要一直開著。

## 4. 不用 Excel 的備案

任何程式只要對本機送 HTTP 即可（例如 XQ 的選股/警示腳本、自己寫的小工具）：

```
curl -X POST http://localhost:8765/api/tick -H "Content-Type: application/json" -d "{\"price\":37010,\"high\":37588,\"low\":36553}"
```

啟動時加 `--listen-only` 就只收這個 API、不讀 Excel。

## 4.5 Telegram 推播（可選，預設關閉）

有新訊號（進場、加碼、出場、停損）時，從你的電腦直接送到 Telegram。token 只放在你電腦的環境變數，**不要貼到對話、不要寫進任何檔案**。

1. 在 Telegram 找 `@BotFather` → `/newbot` 建一個機器人，拿到 token；對那個機器人按 Start、傳一句話。
2. 取得你的 chat id：瀏覽器開 `https://api.telegram.org/bot<你的token>/getUpdates`，找 `"chat":{"id":數字`（這個網址含 token，不要分享）。
3. 在 PowerShell 設環境變數（只對這個視窗有效，要長期用請到「系統內容 → 環境變數」新增）：
   ```
   $env:TELEGRAM_BOT_TOKEN="你的token"
   $env:TELEGRAM_CHAT_ID="你的chat id"
   ```
4. 先送一則測試訊息，確認手機收得到：
   ```
   py server.py --telegram-test
   ```
5. 照第 3 節正常啟動。啟動訊息會寫「Telegram 推播：開」。

注意：
- **網頁要開著**（可以縮在背景分頁），訊號才會送出；關掉網頁就不會推。
- 同一個訊號只送一次，重新整理或重開程式不會重送；重播（`--demo`）不推播。
- 如果你想另外用一個新機器人，只要用新機器人的 token 即可；若沿用原本的「微台機器人」，雲端那邊仍會推「原設定」的訊號，兩邊會混在一起。
- 送出失敗（沒網路、token 錯）時，視窗會出現「Telegram 推播失敗」，30 秒後自動重試。

## 5. 畫面說明

- 最上方橫幅：目前部位（方向、口數、均價、停損、浮動點數）。
- 右上角「報價正常／報價中斷」：超過 60 秒沒新價就轉為中斷。
- 預設用「現行設定」，右上可切換 6 組參數；選擇會記在瀏覽器。
- 事件清單最新在上；可開啟提示音與閃爍。
- 當天資料存在 `live\ticks\日期.json`，重開程式會接續。

## 6. 注意

- 引擎與回測頁同一份（`site/engine.js`），回測與 Python 逐日比對一致；但即時版吃的是 XQ 報價，
  和期交所逐筆成交會有誤差（機器人實盤的報價就曾平均差 2 點、最大 113 點），停損約 60 點，所以進出點可能差幾十點。
- 這是看盤工具，不會下單，也不會推播、不會動 Market- 機器人的任何設定。
