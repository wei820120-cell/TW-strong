"""行情：讀台海期權資料分支的微台逐筆檔，整理成「一場」一個字典，並合成分 K。

資料格式（history/ticks/YYYY-MM-DD.json＝日盤、history/night/YYYY-MM-DDN.json＝夜盤）：
  {date, t:[秒], p:[價], h:[交易所當日高], l:[交易所當日低], closes:[前 10 日收盤，舊到新]（夜盤沒有）}
  每 20 秒取樣一筆；夜盤跨午夜，t 會超過 86400。
注意：取樣價 p 看不到兩次取樣之間的極值，但 h／l（交易所累計高低）會在創新高／新低時跳動，
所以分 K 的高低點要把「h 比上一筆高、l 比上一筆低」的跳動也算進去，否則停損會被低估。
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import tarfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATA_BRANCH = "claude/cool-hamilton-caqjaw"
DAY_OPEN = 8 * 3600 + 45 * 60
NIGHT_OPEN = 15 * 3600
DEFAULT_FLAT = {"day": "13:25", "night": "04:50"}
MAX_GAP_SEC = 120
TZ8 = timezone(timedelta(hours=8))
PKG = Path(__file__).resolve().parent
REPO = PKG.parent


def clock_to_sec(hhmm: str, session: str = "day") -> int:
    h, m = hhmm.split(":")[:2]
    s = int(h) * 3600 + int(m) * 60
    if session == "night" and s < 12 * 3600:      # 夜盤凌晨的時間算隔天
        s += 86400
    return s


def sec_to_clock(sec: float) -> str:
    s = int(sec) % 86400
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}"


def find_data_root(explicit: str | None = None) -> Path | None:
    """依序找：參數 → 環境變數 YT_TICKS_ROOT → yt_learn/.cache/data → 儲存庫本身（若有 history/ticks）。"""
    cands = [explicit, os.environ.get("YT_TICKS_ROOT"), str(PKG / ".cache" / "data"), str(REPO)]
    for c in cands:
        if c and (Path(c) / "history" / "ticks").is_dir():
            return Path(c)
    return None


def sync_data(repo: Path = REPO, dest: Path | None = None, branch: str = DATA_BRANCH) -> dict:
    """把資料分支的 history/ 抽到 yt_learn/.cache/data（只用 git，不連別的網站）。"""
    dest = Path(dest) if dest else PKG / ".cache" / "data"
    subprocess.run(["git", "-C", str(repo), "fetch", "--quiet", "origin", branch], check=True)
    sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "FETCH_HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    blob = subprocess.run(["git", "-C", str(repo), "archive", "FETCH_HEAD", "history"], check=True, capture_output=True).stdout
    if dest.exists():
        import shutil
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(blob)) as tf:
        try:
            tf.extractall(dest, filter="data")
        except TypeError:
            tf.extractall(dest)
    info = {"branch": branch, "sha": sha, "synced_at": datetime.now(TZ8).isoformat(timespec="seconds")}
    (dest / "SOURCE.json").write_text(json.dumps(info, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return info


def _read(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def check_quality(s: dict) -> str | None:
    """不合格回原因字串，合格回 None。鎖漲跌停、資料缺口、提早結束的場次不拿來回測（成交假設不成立）。"""
    t = s["t"]
    kind = s["session"]
    if len(t) < 60:
        return f"資料太少（{len(t)} 筆）"
    if t[0] - s["open_sec"] > 90:
        return "開盤後超過 90 秒才有資料"
    need = clock_to_sec(DEFAULT_FLAT[kind], kind) + 60
    if t[-1] < need:
        return f"資料提早結束（{sec_to_clock(t[-1])}）"
    gap = max(b - a for a, b in zip(t, t[1:]))
    if gap > MAX_GAP_SEC:
        return f"最大缺口 {gap} 秒（可能鎖漲跌停或漏資料）"
    return None


def load_sessions(root: Path) -> list[dict]:
    """讀 root/history/ticks 與 root/history/night，依日期排序；附上前一日收盤與前一日高低。"""
    root = Path(root)
    out: list[dict] = []
    day_by_date: dict[str, dict] = {}
    prev_day = None
    for f in sorted((root / "history" / "ticks").glob("*.json")):
        d = _read(f)
        s = {"key": d["date"], "date": d["date"], "session": "day", "open_sec": DAY_OPEN, "t": d["t"], "p": d["p"],
             "h": d["h"], "l": d["l"], "closes": d.get("closes") or []}
        cd = datetime.strptime(d["date"], "%Y-%m-%d")
        s["prev_close"] = s["closes"][-1] if s["closes"] else (prev_day["p"][-1] if prev_day else None)
        if prev_day and (cd - datetime.strptime(prev_day["date"], "%Y-%m-%d")).days <= 5:
            s["prev_high"], s["prev_low"] = prev_day["h"][-1], prev_day["l"][-1]
        else:
            s["prev_high"] = s["prev_low"] = None
        out.append(s)
        day_by_date[d["date"]] = s
        prev_day = s
    nd = root / "history" / "night"
    for f in sorted(nd.glob("*.json")) if nd.is_dir() else []:
        d = _read(f)
        date = d["date"].rstrip("N")
        s = {"key": d["date"], "date": date, "session": "night", "open_sec": NIGHT_OPEN, "t": d["t"], "p": d["p"],
             "h": d["h"], "l": d["l"], "closes": []}
        ref = day_by_date.get(date)
        s["prev_close"] = ref["p"][-1] if ref else None
        s["prev_high"], s["prev_low"] = (ref["h"][-1], ref["l"][-1]) if ref else (None, None)
        out.append(s)
    out.sort(key=lambda x: (x["date"], x["session"] == "night"))
    for s in out:
        s["quality"] = check_quality(s)
    return out


def make_bars(s: dict, bar_sec: int, flat_sec: int | None = None) -> list[dict]:
    """把 20 秒取樣合成 bar_sec 秒一根的 K。flat_sec 當作一定要切開的邊界（平倉時間那根不跨過去）。"""
    base = s["open_sec"]
    bars: list[dict] = []
    cur = None
    hp = lp = None
    for t, p, hh, ll in zip(s["t"], s["p"], s["h"], s["l"]):
        post = flat_sec is not None and t >= flat_sec
        key = (-1, True) if post else ((t - base) // bar_sec, False)
        if cur is None or key != cur["_k"]:
            if cur:
                bars.append(cur)
            cur = {"_k": key, "t": t if post else base + key[0] * bar_sec, "o": p, "h": p, "l": p, "c": p, "n": 0}
        if p > cur["h"]:
            cur["h"] = p
        if p < cur["l"]:
            cur["l"] = p
        if hp is None:
            # 第一筆取樣時，交易所的當日高低已經包含開盤到第一筆之間的成交（開盤區間要用到）
            cur["h"], cur["l"] = max(cur["h"], hh), min(cur["l"], ll)
        if hp is not None and hh > hp and hh > cur["h"]:
            cur["h"] = hh          # 兩次取樣之間創了新高
        if lp is not None and ll < lp and ll < cur["l"]:
            cur["l"] = ll
        cur["c"] = p
        cur["n"] += 1
        hp, lp = hh, ll
    if cur:
        bars.append(cur)
    for b in bars:
        b.pop("_k", None)
    return bars
