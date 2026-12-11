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
python live\server.py --demo 2026-12-11 --speed 20
```

瀏覽器開 `http://localhost:8765`。畫面會以 20 倍速重播 12/11 當天，
應該看到 09:03 做空進場、後續加碼、13:10 減半、13:25 出場。確認畫面正常再接 XQ。

## 3. 接 XQ

XQ 需要先把「微台近月」的**成交價、當日最高、當日最低**即時送進 Excel 的三個儲存格
（XQ 全球贏家內建的 Excel 即時報價功能；實際選單與公式名稱請以你的 XQ 版本為準，我沒有驗證過）。
假設放在 `Sheet1` 的 B2（成交）、B3（最高）、B4（最低），Excel 保持開啟，然後：

```
python live\server.py --excel-sheet "Sheet1" --price B2 --high B3 --low B4
```

- `--poll 5`：每 5 秒讀一次（預設）。
- `--excel-book 檔名.xlsx`：同時開多個活頁簿時指定。
- 只有「成交價」也能跑（不給 `--high/--low`，高低由收到的價格自己累計；但盤前已發生的高低會缺）。
- 時間以電腦時鐘（台北時間）為準，視窗 08:45–13:45；日盤策略 09:00 起才會判斷。

> 這條 Excel 路徑**尚未在真實 XQ 上測過**，第一次請在盤中先看「最新價」是否和 XQ 一致。

## 4. 不用 Excel 的備案

任何程式只要對本機送 HTTP 即可（例如 XQ 的選股/警示腳本、自己寫的小工具）：

```
curl -X POST http://localhost:8765/api/tick -H "Content-Type: application/json" -d "{\"price\":37010,\"high\":37588,\"low\":36553}"
```

啟動時加 `--listen-only` 就只收這個 API、不讀 Excel。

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
