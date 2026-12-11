#!/usr/bin/env python3
"""期交所「期貨每筆成交資料」每日檔 → 微台近月日盤報價（回測用）。只用標準函式庫。

  python3 tools/taifex_daily.py                  # 下載今天（台北時間）那一天
  python3 tools/taifex_daily.py 2026-12-11 …     # 下載指定日期
  python3 tools/taifex_daily.py --catch-up       # 補抓期交所網頁上最近 30 天裡還沒存的日子
  python3 tools/taifex_daily.py --build          # 把 history/ticks/*.json 合併成 site/data.json（回測頁面用）

每一天存成 history/ticks/YYYY-MM-DD.json：{date, t:[秒], p:[價], h:[當時今日高], l:[當時今日低], closes:[前10天收盤]}。
微台（MTX）近月、非價差、日盤 08:45–13:45，每 20 秒取最後一筆成交價；h、l 是到那一刻為止整場日盤的高低（等於交易所的今日高低）。
期交所只保留最近 30 天，所以每天要存起來，過了就抓不回來。
"""
import csv, io, json, re, subprocess, sys, zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HIST = ROOT / "history" / "ticks"
SITE = ROOT / "site"
BASE = "https://www.taifex.com.tw/file/taifex/Dailydownload/DailydownloadCSV/Daily_{y}_{m}_{d}.zip"
LIST_PAGE = "https://www.taifex.com.tw/cht/3/dlFutPrevious30DaysSalesData"
STEP = 20
TZ = timezone(timedelta(hours=8))


def fetch(url: str, timeout: int = 240) -> bytes | None:
    """用 curl 抓（會走工作階段的代理與憑證）；期交所找不到檔案時會 302 到 404 頁，回 None。"""
    r = subprocess.run(["curl", "-sS", "-m", str(timeout), "-o", "-", "-w", "\n%{http_code}", url], capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(f"curl 失敗（{r.returncode}）：{r.stderr.decode(errors='ignore')[:200]}")
    body, _, code = r.stdout.rpartition(b"\n")
    return body if code.strip() == b"200" else None


def parse_zip(blob: bytes) -> dict[str, dict]:
    """zip 內容 → {日期: {t,p,h,l}}（只含微台近月日盤）。"""
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        text = z.read(name).decode("big5", errors="ignore")
    rd = csv.reader(io.StringIO(text))
    next(rd, None)
    rows, months = [], set()
    for a in rd:
        if len(a) < 7 or a[1].strip() != "MTX":
            continue
        m = a[2].strip()
        if not re.fullmatch(r"\d{6}", m):
            continue                                   # 價差（含 /）、週選（含 W）
        t = a[3].strip().zfill(6)
        if not ("084000" <= t < "150000"):
            continue                                   # 只留日盤
        try:
            price = float(a[4])
        except ValueError:
            continue
        months.add(m)
        rows.append((m, a[0].strip(), int(t[:2]) * 3600 + int(t[2:4]) * 60 + int(t[4:]), price))
    if not rows:
        return {}
    near = min(months)
    by: dict[str, list] = {}
    for m, d, s, p in rows:
        if m == near:
            by.setdefault(d, []).append((s, p))
    out = {}
    for d, rs in by.items():
        rs.sort(key=lambda x: x[0])
        t, p, h, l = [], [], [], []
        hi, lo, bucket, cur = -1e18, 1e18, None, None
        for s, price in rs:
            hi, lo = max(hi, price), min(lo, price)
            b = s // STEP
            if bucket is not None and b != bucket:
                t.append(cur[0]); p.append(cur[1]); h.append(cur[2]); l.append(cur[3])
            bucket, cur = b, (s, price, hi, lo)
        t.append(cur[0]); p.append(cur[1]); h.append(cur[2]); l.append(cur[3])
        out[f"{d[:4]}-{d[4:6]}-{d[6:]}"] = {"t": t, "p": p, "h": h, "l": l}
    return out


def save_day(date: str, day: dict) -> Path:
    HIST.mkdir(parents=True, exist_ok=True)
    path = HIST / f"{date}.json"
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    rec = {"date": date, **day}
    if old.get("closes") is not None:
        rec["closes"] = old["closes"]                   # 之前算好的前幾天收盤不要動（保持回測可重現）
    path.write_text(json.dumps(rec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return path


def download(date: str) -> str:
    y, m, d = date.split("-")
    blob = fetch(BASE.format(y=y, m=m, d=d))
    if blob is None:
        return f"{date}：期交所還沒有這一天的檔案（休市日，或還沒上傳）"
    days = parse_zip(blob)
    if date not in days:
        return f"{date}：檔案裡沒有微台日盤資料"
    p = save_day(date, days[date])
    return f"{date}：存好 {p.relative_to(ROOT)}（{len(days[date]['t'])} 筆）"


def catch_up() -> list[str]:
    page = (fetch(LIST_PAGE) or b"").decode("utf-8", errors="ignore")
    dates = sorted(set(re.findall(r"DailydownloadCSV/Daily_(\d{4})_(\d{2})_(\d{2})\.zip", page)))
    msgs = []
    for y, m, d in dates:
        date = f"{y}-{m}-{d}"
        if not (HIST / f"{date}.json").exists():
            msgs.append(download(date))
    return msgs or ["沒有缺的日子"]


def build() -> str:
    """合併成回測頁面用的 site/data.json；還沒有 closes 的日子用前一天最後一筆報價補。"""
    days = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(HIST.glob("*.json"))]
    for i, d in enumerate(days):
        if d.get("closes") is None:
            d["closes"] = [x["p"][-1] for x in days[max(0, i - 10):i]]
            save_day_path = HIST / f"{d['date']}.json"
            save_day_path.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    SITE.mkdir(exist_ok=True)
    (SITE / "data.json").write_text(json.dumps({"source": "期交所微台(MTX)近月逐筆成交，20秒取樣", "days": days},
                                               ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return f"site/data.json：{len(days)} 天（{days[0]['date']} ～ {days[-1]['date']}）"


def main(argv: list[str]) -> int:
    if "--build" in argv:
        print(build()); return 0
    if "--catch-up" in argv:
        print("\n".join(catch_up())); print(build()); return 0
    dates = [a for a in argv if re.fullmatch(r"\d{4}-\d{2}-\d{2}", a)] or [datetime.now(TZ).strftime("%Y-%m-%d")]
    code = 0
    for d in dates:
        msg = download(d); print(msg)
        if "存好" not in msg:
            code = 3
    if code == 0:
        print(build())
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
