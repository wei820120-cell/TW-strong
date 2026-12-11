#!/usr/bin/env python3
"""突破策略A 即時看盤（本機版）。只用標準函式庫；Excel 報價來源另需 pywin32（pip install pywin32，只限 Windows）。

  python live\\server.py --excel-sheet "Sheet1" --price B2 --high B3 --low B4     # 讀已開著的 Excel 儲存格（XQ 即時報價連到那裡）
  python live\\server.py --demo 2026-12-11 --speed 20                            # 不用 XQ：把某一天的歷史報價加速重播，先看畫面長怎樣
  python live\\server.py --listen-only                                           # 不主動抓報價，只等別的程式 POST 到 /api/tick

然後瀏覽器開 http://localhost:8765 。這是計畫帳模擬：只畫訊號，不下單，也不連任何線上設定。
每 20 秒存一筆報價（跟回測一樣的取樣方式），日盤 08:45–13:45 以外的報價不收。
"""
import argparse, json, sys, threading, time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HIST = ROOT / "history" / "ticks"
LIVE = ROOT / "live" / "ticks"
SITE = ROOT / "site"
TZ = timezone(timedelta(hours=8))
STEP = 20
OPEN_S, CLOSE_S = 8 * 3600 + 45 * 60, 13 * 3600 + 45 * 60


class Store:
    """今天的報價：每 STEP 秒收一筆（那一段最後一次讀到的價格，h／l＝到那一刻為止的今日高低）。"""

    def __init__(self, date: str):
        self.lock = threading.Lock()
        self.date = date
        self.t, self.p, self.h, self.l = [], [], [], []
        self.bucket = None
        self.cur = None            # 目前這一段最後一次讀數 (sec, price, hi, lo)
        self.last_seen = None      # 最後一次收到讀數的時間（給頁面判斷報價有沒有中斷）
        self.hi = self.lo = None
        LIVE.mkdir(parents=True, exist_ok=True)
        path = LIVE / f"{date}.json"
        if path.exists():          # 重新啟動不丟資料
            d = json.loads(path.read_text(encoding="utf-8"))
            self.t, self.p, self.h, self.l = d["t"], d["p"], d["h"], d["l"]
            if self.t:
                self.bucket = self.t[-1] // STEP
                self.hi, self.lo = max(self.h), min(self.l)

    def add(self, sec: int, price: float, hi: float | None = None, lo: float | None = None) -> None:
        if not (OPEN_S <= sec <= CLOSE_S) or not (price > 0):
            return
        with self.lock:
            hi = max(x for x in (price, hi, self.hi) if x is not None)
            lo = min(x for x in (price, lo, self.lo) if x is not None)
            self.hi, self.lo = hi, lo
            b = sec // STEP
            if self.cur and self.bucket is not None and b != self.bucket:
                self._commit()
            self.bucket = b
            self.cur = (sec, price, hi, lo)
            self.last_seen = time.time()

    def _commit(self) -> None:
        s, p, h, l = self.cur
        if self.t and s <= self.t[-1]:
            return
        self.t.append(s); self.p.append(p); self.h.append(h); self.l.append(l)
        (LIVE / f"{self.date}.json").write_text(json.dumps({"date": self.date, "t": self.t, "p": self.p, "h": self.h, "l": self.l},
                                                           separators=(",", ":")), encoding="utf-8")

    def flush(self) -> None:
        with self.lock:
            if self.cur:
                self._commit()

    def snapshot(self) -> dict:
        with self.lock:
            cur = {"sec": self.cur[0], "price": self.cur[1], "hi": self.cur[2], "lo": self.cur[3]} if self.cur else None
            age = None if self.last_seen is None else round(time.time() - self.last_seen, 1)
            return {"date": self.date, "t": list(self.t), "p": list(self.p), "h": list(self.h), "l": list(self.l),
                    "closes": closes_before(self.date), "now": cur, "ageSec": age}


def closes_before(date: str) -> list[float]:
    """前 10 個交易日的日收盤（斷頭日型提早出場要用）；用每天最後一筆報價。
    歷史檔（期交所逐筆）優先；沒有的日子用本機自己存的 live/ticks（只收有跑到收盤的日子）。"""
    days = {}
    for folder in (LIVE, HIST):                     # 後讀的 HIST 覆蓋同日的 live
        for p in folder.glob("*.json"):
            if p.stem < date:
                d = json.loads(p.read_text(encoding="utf-8"))
                if d.get("p"):
                    days[p.stem] = d["p"][-1]
    return [days[k] for k in sorted(days)][-10:]


# ---------------------------------------------------------------- 報價來源
def source_excel(store: Store, a) -> None:
    """讀已經開著的 Excel 儲存格（XQ 的即時報價連到那幾格）。每 a.poll 秒讀一次。"""
    try:
        import win32com.client
    except ImportError:
        print("找不到 pywin32：請先執行  pip install pywin32", file=sys.stderr); return
    xl, warned = None, 0
    while True:
        try:
            if xl is None:
                xl = win32com.client.GetActiveObject("Excel.Application")
            wb = xl.Workbooks(a.excel_book) if a.excel_book else xl.ActiveWorkbook
            ws = wb.Worksheets(a.excel_sheet) if a.excel_sheet else wb.ActiveSheet
            def num(cell):
                v = ws.Range(cell).Value if cell else None
                return float(v) if isinstance(v, (int, float)) and v > 0 else None
            price = num(a.price)
            if price:
                now = datetime.now(TZ)
                store.add(now.hour * 3600 + now.minute * 60 + now.second, price, num(a.high), num(a.low))
            elif time.time() - warned > 30:
                warned = time.time(); print("Excel 的價格儲存格現在不是數字（XQ 還沒連上？）", file=sys.stderr)
        except Exception as e:                      # Excel 關掉、重開、COM 忙線：下一輪重連
            xl = None
            if time.time() - warned > 30:
                warned = time.time(); print("讀不到 Excel：", e, file=sys.stderr)
        time.sleep(a.poll)


def source_demo(store: Store, date: str, speed: float) -> None:
    """把歷史某一天的報價加速重播（每筆原本隔 20 秒，現在隔 20/speed 秒），給你先看畫面。"""
    d = json.loads((HIST / f"{date}.json").read_text(encoding="utf-8"))
    for s, p, h, l in zip(d["t"], d["p"], d["h"], d["l"]):
        store.add(s, p, h, l)
        time.sleep(STEP / speed)
    store.flush()
    print("重播完畢")


# ---------------------------------------------------------------- HTTP
def make_handler(store: Store):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/api/today":
                return self._send(200, json.dumps(store.snapshot()).encode(), "application/json; charset=utf-8")
            files = {"/": (ROOT / "live" / "live.html", "text/html; charset=utf-8"),
                     "/engine.js": (SITE / "engine.js", "application/javascript; charset=utf-8")}
            if path in files and files[path][0].exists():
                return self._send(200, files[path][0].read_bytes(), files[path][1])
            self._send(404, b"not found", "text/plain")

        def do_POST(self):
            if self.path.split("?")[0] != "/api/tick":
                return self._send(404, b"not found", "text/plain")
            try:
                n = int(self.headers.get("Content-Length") or 0)
                j = json.loads(self.rfile.read(n) or b"{}")
                now = datetime.now(TZ)
                sec = int(j.get("sec") or (now.hour * 3600 + now.minute * 60 + now.second))
                store.add(sec, float(j["price"]), j.get("high"), j.get("low"))
                self._send(200, b'{"ok":true}', "application/json")
            except Exception as e:
                self._send(400, json.dumps({"error": str(e)}).encode(), "application/json")
    return H


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--excel-book"); ap.add_argument("--excel-sheet")
    ap.add_argument("--price", help="成交價的儲存格，例如 B2"); ap.add_argument("--high", help="今日最高價的儲存格"); ap.add_argument("--low", help="今日最低價的儲存格")
    ap.add_argument("--poll", type=float, default=5.0, help="讀 Excel 的間隔（秒）")
    ap.add_argument("--demo", metavar="YYYY-MM-DD"); ap.add_argument("--speed", type=float, default=20.0)
    ap.add_argument("--listen-only", action="store_true")
    a = ap.parse_args()
    date = a.demo or datetime.now(TZ).strftime("%Y-%m-%d")
    if a.demo:
        for f in LIVE.glob(f"{date}.json"):          # 重播每次從頭開始，不沿用上次留下的檔
            f.unlink()
    store = Store(date)
    if a.demo:
        threading.Thread(target=source_demo, args=(store, a.demo, a.speed), daemon=True).start()
    elif a.price:
        threading.Thread(target=source_excel, args=(store, a), daemon=True).start()
    elif not a.listen_only:
        ap.error("請指定報價來源：--price B2（讀 Excel）、--demo 日期（重播），或 --listen-only")
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(store))
    print(f"即時看盤已啟動：http://localhost:{a.port}   （{date}，Ctrl+C 結束）")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
