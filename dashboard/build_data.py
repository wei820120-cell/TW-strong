#!/usr/bin/env python3
"""把既有系統的資料整理成「台股情報中心」頁面用的 JSON（唯讀；只讀快照目錄，不連網、不動任何 repo）。

來源（快照目錄通常由 refresh.py 用 git archive 產生；也可以自己指定）：
  Market- main：state/futures_ticks、state/futures_log.json、reports/*.md、research/index.json＋data、
                state/trade、state/cards_sent.json、state/market_stress.json
  TW-strong 台海期權資料分支：history/ticks（期交所逐筆，20 秒取樣）
輸出：data/*.json（陣列一筆一行）＋ data/meta.json。
每一組資料各自建、各自失敗：某一組出錯不會拖垮其他組（meta.failed 會列出，refresh.py 會跳過不發布）。

用法：python3 build_data.py [--mkt DIR] [--tw DIR] [--out DIR] [--anchor YYYY-MM-DD] [--now 'YYYY-MM-DD HH:MM'] [--src JSON]
日期預設用台北時間今天；研究／選股／新聞／加權指數／進出場卡片保留近 30 天，期貨 K 棒與微台計畫帳保留近 90 天。
"""
import argparse
import glob
import json
import os
import re
import sys
import traceback
from datetime import date, datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
TPE = timezone(timedelta(hours=8))                 # 台北沒有日光節約時間，固定 +8
SNAP_MKT = os.path.join(HERE, "_snap", "mkt")
SNAP_TW = os.path.join(HERE, "_snap", "tw")
SNAP_VOL = None         # 成交量補數字的來源目錄（volume_fetch.py 存的 <日期>.json；沒給就不補）
VOL_STAT = {}           # 日期 → [選股表有成交量的檔數, 總檔數]（main 印出、寫進 meta）
OUT = os.path.join(HERE, "data")

WINDOW_DAYS = 30        # 研究／選股／新聞／加權指數／進出場卡片保留近 30 天
FUT_DAYS = 90           # 期貨 K 棒與微台計畫帳保留近 90 天（資料量小）
ANCHOR = CUTOFF = FUT_CUTOFF = None
WARNINGS = []
FAILED = []
REPORT_GLOB = "reports/[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9].md"   # 不寫死年份，跨年也能用


def warn(msg):
    WARNINGS.append(msg)
    print("WARN:", msg, file=sys.stderr)


def setup(mkt=None, tw=None, out=None, anchor=None, vol=None):
    """設定來源／輸出目錄與日期窗（anchor 預設＝台北今天）。"""
    global SNAP_MKT, SNAP_TW, SNAP_VOL, OUT, ANCHOR, CUTOFF, FUT_CUTOFF
    SNAP_MKT = mkt or SNAP_MKT
    SNAP_TW = tw or SNAP_TW
    SNAP_VOL = vol or SNAP_VOL
    OUT = out or OUT
    ANCHOR = anchor or datetime.now(TPE).date()
    CUTOFF = ANCHOR - timedelta(days=WINDOW_DAYS - 1)
    FUT_CUTOFF = ANCHOR - timedelta(days=FUT_DAYS - 1)
    os.makedirs(OUT, exist_ok=True)


def _atomic(path, write):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        write(f)
    os.replace(tmp, path)


def jdump_lines(path, rows):
    """陣列一筆一行（好讀、好 diff）；先寫暫存檔再改名，失敗不會留下寫一半的檔。"""
    def w(f):
        f.write("[\n")
        for i, r in enumerate(rows):
            f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")))
            f.write(",\n" if i < len(rows) - 1 else "\n")
        f.write("]\n")
    _atomic(path, w)


def jdump(path, obj):
    _atomic(path, lambda f: json.dump(obj, f, ensure_ascii=False, separators=(",", ":")))


# ───────────────────────── 台海期權：K 棒 ─────────────────────────
def minute_bars(samples):
    """samples: [(分鐘數, 價)] 依時間排序 → 1 分 K：[[分, 開, 高, 低, 收]]。"""
    bars, cur = [], None
    for m, p in samples:
        if cur is None or cur[0] != m:
            if cur is not None:
                bars.append(cur)
            cur = [m, p, p, p, p]
        else:
            cur[2] = max(cur[2], p)
            cur[3] = min(cur[3], p)
            cur[4] = p
    if cur is not None:
        bars.append(cur)
    return bars


def load_tw():
    out = {}
    for f in sorted(glob.glob(os.path.join(SNAP_TW, "history/ticks/*.json"))):
        try:
            d = json.load(open(f, encoding="utf-8"))
            s = [(t // 60, float(p)) for t, p in zip(d["t"], d["p"])]
            out[d["date"]] = {
                "src": "tw20", "s": "day", "bars": minute_bars(s),
                "hi": float(d["h"][-1]), "lo": float(d["l"][-1]), "closes": d.get("closes") or [],
            }
        except Exception as e:      # 單一天壞檔不要拖垮整頁
            warn(f"台海期權逐筆檔略過 {os.path.basename(f)}：{type(e).__name__}: {e}")
    return out


def iso_minutes(ts, base):
    """'2026-12-10T15:00:11+08:00' → 距 base 日 00:00 的分鐘數（跨午夜的夜盤會 >1440）。"""
    dt = datetime.fromisoformat(ts)
    d0 = datetime(base.year, base.month, base.day, tzinfo=dt.tzinfo)
    return int((dt - d0).total_seconds() // 60)


def load_mkt():
    out = {}
    for f in sorted(glob.glob(os.path.join(SNAP_MKT, "state/futures_ticks/*.json"))):
        try:
            d = json.load(open(f, encoding="utf-8"))
            key = d["date"]
            night = key.endswith("N")
            base = date.fromisoformat(key[:10])
            s = [(iso_minutes(t, base), float(p)) for t, p in d["ticks"]]
            if not s:
                continue
            ex = d.get("exch") or []
            hi = max([e[0] for e in ex if e and e[0]] or [max(p for _, p in s)])
            lo = min([e[1] for e in ex if e and e[1]] or [min(p for _, p in s)])
            out[key] = {"src": "mkt", "s": "night" if night else "day", "bars": minute_bars(s), "hi": float(hi), "lo": float(lo), "closes": []}
        except Exception as e:
            warn(f"輪詢報價檔略過 {os.path.basename(f)}：{type(e).__name__}: {e}")
    return out


def event_dir(kind, text):
    if kind in ("進場", "加碼"):
        if "做多" in text or "（多）" in text or "🔺" in text:
            return "L"
        if "做空" in text or "（空）" in text or "🔻" in text:
            return "S"
    return None


def load_log():
    return json.load(open(os.path.join(SNAP_MKT, "state/futures_log.json"), encoding="utf-8"))["sessions"]


def build_futures():
    tw, mk = load_tw(), load_mkt()
    log = load_log()
    logmap = {(x["date"], x["session"]): x for x in log}

    recs = {}
    for key in sorted(set(tw) | set(mk)):
        night = key.endswith("N")
        d = key[:10]
        sess = "night" if night else "day"
        # 日盤：期交所逐筆（20 秒取樣）比輪詢取樣密，優先用；夜盤只有輪詢檔
        src = tw[key] if (key in tw) else mk[key]
        recs[(d, sess)] = dict(src)
    rows = []
    prev_close = None
    for (d, sess) in sorted(recs, key=lambda k: (k[0], 0 if k[1] == "day" else 1)):
        r = recs[(d, sess)]
        bars = r["bars"]
        if not bars:
            continue
        o, c = bars[0][1], bars[-1][4]
        hi = max(r["hi"], max(b[2] for b in bars))
        lo = min(r["lo"], min(b[3] for b in bars))
        pc = None
        if sess == "day":
            if prev_close is not None:
                pc = prev_close
            elif r["closes"]:
                pc = float(r["closes"][-1])
        else:
            pc = prev_close            # 夜盤的前收＝當天日盤收盤
        lg = logmap.get((d, sess))
        ev, sm = [], None
        if lg:
            base = date.fromisoformat(d)
            for e in lg.get("events", []):
                try:
                    mm = iso_minutes(e["ts"], base)
                except Exception:
                    continue
                ev.append({"m": mm, "k": e["kind"], "p": e.get("price"), "dr": event_dir(e["kind"], e.get("text", "")), "x": e.get("text", "")[:260],
                           "lots": e.get("lots_after"), "pts": e.get("pts_after")})
            s = lg.get("summary") or {}
            sm = {k: s.get(k) for k in ("dir", "entries", "adds", "pts", "twd", "qualified", "range_pct", "halted")}
        rows.append({"d": d, "s": sess, "src": r["src"], "o": o, "h": hi, "l": lo, "c": c, "pc": pc, "bars": bars, "ev": ev, "sm": sm})
        if sess == "day":
            prev_close = c
    # 前收要用完整序列算完才裁窗，窗內第一天的前收才不會掉
    cut = FUT_CUTOFF.isoformat()
    return [r for r in rows if r["d"] >= cut]


def build_ledger():
    """微台計畫帳（模擬）：每場損益與累計（累計從系統開始記帳起算，窗外的場次只是不顯示）。

    只算日盤（session == "day"，含補錄）：跟 Market- 自己的月結／年度績效表同一個口徑。
    系統從 2026-12-24 起日盤、夜盤（夜盤策略N1）、A1 一口版（影子，session == "day1"）各自獨立記帳、累計不加總
    （futures_log.py 的 STRAT 註解），這張卡片不能把三本帳加在一起；夜盤與影子帳的報價／訊號仍照舊顯示在期貨頁。
    """
    rows = []
    cum = 0.0
    cut = FUT_CUTOFF.isoformat()
    for x in load_log():
        if x.get("session") != "day":
            continue
        s = x.get("summary") or {}
        twd = s.get("twd")
        if isinstance(twd, (int, float)):
            cum += twd
        if x["date"] < cut:
            continue
        rows.append({"d": x["date"], "s": x["session"], "src": x.get("source"), "dir": s.get("dir"), "n": s.get("entries"), "add": s.get("adds"),
                     "pts": s.get("pts"), "twd": twd, "cum": round(cum), "q": s.get("qualified"), "rng": s.get("range_pct")})
    return rows


# ───────────────────────── 盤後報告：選股／新聞／加權 ─────────────────────────
def split_sections(text):
    """依 '## ' 標題切段 → [(標題, 內文)]。"""
    parts = re.split(r"^## ", text, flags=re.M)
    out = []
    for p in parts[1:]:
        head, _, body = p.partition("\n")
        out.append((head.strip(), body))
    return out


def parse_tables(body):
    """內文中的 markdown 表格 → [(上方 ### 小標或 '', 欄名, [列])]。"""
    lines = body.split("\n")
    tables, sub, i = [], "", 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("### "):
            sub = ln[4:].strip()
        if ln.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[-| :]+\|$", lines[i + 1].strip()):
            hdr = [c.strip() for c in ln.strip().strip("|").split("|")]
            rows, j = [], i + 2
            while j < len(lines) and lines[j].startswith("|"):
                cells = [c.strip() for c in lines[j].strip().strip("|").split("|")]
                rows.append(cells)
                j += 1
            tables.append((sub, hdr, rows))
            i = j
            continue
        i += 1
    return tables


def num(s):
    try:
        return float(str(s).replace(",", "").replace("%", "").replace("+", ""))
    except Exception:
        return None


def clean(s, n=None):
    s = re.sub(r"\s+", " ", s or "").strip()
    return s[:n] if n else s


PICK_MAP = {"代號": "c", "名稱": "n", "漲跌%": "chg", "量比": "vr", "法人(億)": "inst", "族群": "grp", "漲價": "px", "股票期貨": "fut", "分數": "sc",
            "理由": "why", "新聞": "news", "近5日%": "r5", "警示": "warn",
            "成交量(張)": "vol", "成交(億)": "amt"}       # 後兩欄是 2026-12-30 起報告才有（舊報告沒有這兩欄 → 該列沒有 vol／amt，頁面顯示「—」）
CONTRA_MAP = {"代號": "c", "名稱": "n", "漲跌%": "chg", "相對大盤(pp)": "rel", "前日漲跌%": "pchg", "量比": "vr", "成交(億)": "amt", "法人(億)": "inst",
              "月營收年增%": "yoy", "類型": "typ", "備註": "note", "族群": "grp"}
NUMKEYS = {"chg", "vr", "inst", "sc", "r5", "rel", "pchg", "amt", "yoy", "vol"}


def rows_to_dicts(hdr, rows, mapping):
    out = []
    for cells in rows:
        d = {}
        for h, v in zip(hdr, cells):
            k = mapping.get(h)
            if not k:
                continue
            if k in NUMKEYS:
                n = num(v)
                if n is not None:
                    d[k] = n
            else:
                v = clean(v, 140 if k in ("why", "news", "note", "grp") else 40)
                if v:
                    d[k] = v
        if d.get("c"):
            out.append(d)
    return out


def load_volfill():
    """volume_fetch.py 存的 <日期>.json → {日期: {代號: [張, 億]}}（目錄裡有幾個讀幾個；壞檔略過；沒給目錄就是空的）。"""
    out = {}
    if not SNAP_VOL or not os.path.isdir(SNAP_VOL):
        return out
    for f in sorted(glob.glob(os.path.join(SNAP_VOL, "**", "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9].json"), recursive=True)):
        try:
            obj = json.load(open(f, encoding="utf-8"))
            ds = obj.get("date") or os.path.basename(f)[:-5]
            date.fromisoformat(ds)
            rows = obj["rows"]
            if not isinstance(rows, dict):
                raise ValueError("rows 不是物件")
            out.setdefault(ds, {}).update(rows)
        except Exception as e:
            warn(f"成交量檔略過 {os.path.basename(f)}：{type(e).__name__}: {e}")
    return out


def fill_volume(picks_rows, dstr, volfill):
    """選股表那一天的每一列：報告自己有「成交量(張)」就用報告的；沒有就用 volume_fetch.py 抓的官方盤後行情補（同日期、同代號才補）。
    成交(億)同理，各自只補空的。回傳這一天有成交量的檔數。"""
    day = volfill.get(dstr) or {}
    for r in picks_rows:
        hit = day.get(r.get("c"))
        if not hit or not isinstance(hit, (list, tuple)) or len(hit) < 2:
            continue
        if "vol" not in r and hit[0] is not None:
            r["vol"] = hit[0]
        if "amt" not in r and hit[1] is not None:
            r["amt"] = hit[1]
    return sum(1 for r in picks_rows if "vol" in r)


def build_reports():
    picks, news, taiex = [], [], []
    volfill = load_volfill()

    def one(f):
        dstr = os.path.basename(f)[:-3]
        d = date.fromisoformat(dstr)
        if d < FUT_CUTOFF:           # 加權指數那幾列很小，多留一點（窗內第一天才有前一天可比）
            return
        text = open(f, encoding="utf-8").read()
        gen = re.search(r"產生時間\s*[\d-]+\s*([\d:]+)", text)
        secs = split_sections(text)
        # 加權指數（只有新版報告有）
        m = re.search(r"加權\s*([\d,]+)\s*｜月線\s*([\d,]+)\s*｜季線\s*([\d,]+)\s*｜年線\s*([\d,]+)", text)
        if m:
            row = {"d": dstr, "c": num(m.group(1)), "ma20": num(m.group(2)), "ma60": num(m.group(3)), "ma240": num(m.group(4))}
            for lab, key in (("週線", "ma5"), ("半年線", "ma120")):
                mm = re.search(r"\|\s*%s[^|]*\|\s*([\d,]+)\s*\|" % lab, text)
                if mm:
                    row[key] = num(mm.group(1))
            taiex.append(row)
        if d < CUTOFF:
            return
        pk, contra, reasons = [], [], {}
        for head, body in secs:
            if head.startswith("0. 今日強勢標的"):
                for sub, hdr, rows in parse_tables(body):
                    pk = rows_to_dicts(hdr, rows, PICK_MAP)
                    break
            elif head.startswith("0b."):
                for sub, hdr, rows in parse_tables(body):
                    contra = rows_to_dicts(hdr, rows, CONTRA_MAP)
                    break
            elif head.startswith("0c."):
                for sub, hdr, rows in parse_tables(body):
                    for cells in rows:
                        dd = dict(zip(hdr, cells))
                        code = dd.get("代號", "")
                        if code:
                            reasons[code] = {"t": clean(dd.get("原因類型"), 20), "x": clean(dd.get("原因"), 160), "s": clean(dd.get("出處"), 40)}
                    break
            elif head.startswith("8."):
                tabs = parse_tables(body)
                hot_titles = set()
                for sub, hdr, rows in tabs:
                    is_all = sub.startswith("全部新聞訊號")
                    is_hot = sub.startswith("🚨")
                    if not (is_all or is_hot):
                        continue
                    for cells in rows:
                        dd = dict(zip(hdr, cells))
                        tm = re.match(r"\[(.*)\]\((.*)\)\s*$", dd.get("標題", ""), flags=re.S)
                        title = clean(tm.group(1)) if tm else clean(dd.get("標題"))
                        url = tm.group(2).strip() if tm else ""
                        if is_hot:
                            hot_titles.add(title)
                            continue
                        news.append({"d": dstr, "sc": num(dd.get("分數")), "sig": clean(dd.get("訊號"), 90), "codes": clean(dd.get("相關個股"), 40),
                                     "t": title, "u": url, "src": clean(dd.get("來源"), 20), "at": clean(dd.get("時間"), 25)})
                for n in news:
                    if n["d"] == dstr and n["t"] in hot_titles:
                        n["hot"] = 1
        for r in contra:
            rs = reasons.get(r["c"])
            if rs:
                r["why"] = rs
        VOL_STAT[dstr] = [fill_volume(pk, dstr, volfill), len(pk)]
        picks.append({"d": dstr, "gen": gen.group(1) if gen else "", "picks": pk, "contra": contra})

    for f in sorted(glob.glob(os.path.join(SNAP_MKT, REPORT_GLOB))):     # 檔名 YYYY-MM-DD.md；latest.md 不吃
        try:
            one(f)
        except Exception as e:       # 單一份報告格式怪就略過，不拖垮整頁
            warn(f"報告略過 {os.path.basename(f)}：{type(e).__name__}: {e}")
    return picks, news, taiex


def build_stress():
    d = json.load(open(os.path.join(SNAP_MKT, "state/market_stress.json"), encoding="utf-8"))["days"]
    return {x["d"]: {"amt": round(x["value"] / 1e8), "up": x["up"], "down": x["down"], "lu": x["lu"], "ld": x["ld"], "lvl": x["level"]} for x in d}


# ───────────────────────── 研究庫 ─────────────────────────
IMP_RANK = {"受惠": 0, "受傷": 1, "中性": 2}


def norm_imp(s):
    s = (s or "").strip()
    if s.startswith("受惠"):
        return "受惠"
    if s.startswith("受傷"):
        return "受傷"
    if s.startswith("中性"):
        return "中性"
    return "其他"


def research_first_dates():
    """每個題材「第一次研究」的日期（題材檔名後綴 → YYYY-MM-DD）。
    研究庫的 .md 檔名開頭是日期（YYYY-MM-DD-題材.md）；題材之後被更新時會多出一份新日期的檔，而 index.json 只記最新那份，
    直接拿 index 的日期會把「12/23 更新過的舊題材」算成 12/23 新研究的。同題材所有檔名日期取最小值，才是原始研究日。
    檔名清單由 refresh.py 存在 research/_files.txt；沒有這個檔就退回 index 的日期。"""
    first = {}
    p = os.path.join(SNAP_MKT, "research", "_files.txt")
    if not os.path.exists(p):
        return first
    for ln in open(p, encoding="utf-8").read().splitlines():
        m = re.match(r"^(?:research/)?(\d{4}-\d{2}-\d{2})-(.+)\.md$", ln.strip())
        if m:
            first[m.group(2)] = min(first.get(m.group(2), m.group(1)), m.group(1))
    return first


def build_research():
    idx = json.load(open(os.path.join(SNAP_MKT, "research/index.json"), encoding="utf-8"))
    first = research_first_dates()
    data = {}
    for f in glob.glob(os.path.join(SNAP_MKT, "research/data/*.json")):
        try:
            j = json.load(open(f, encoding="utf-8"))
            data[j["topic"]] = j
        except Exception:
            pass
    rows = []
    for topic, meta in idx.items():
        try:
            d = date.fromisoformat(str(meta["date"])[:10])
        except Exception:
            warn(f"研究索引略過（日期無法解析）：{topic[:40]}")
            continue
        mf = re.match(r"^\d{4}-\d{2}-\d{2}-(.+)\.md$", str(meta.get("file", "")))
        f0 = first.get(mf.group(1)) if mf else None
        if f0:
            try:
                d = min(d, date.fromisoformat(f0))       # 原始研究日（見 research_first_dates）
            except ValueError:
                pass
        if d < CUTOFF:
            continue
        j = data.get(topic, {})
        stocks = {}
        for layer in j.get("layers", []) or []:
            for s in layer.get("tw_stocks", []) or []:
                code = str(s.get("code", "")).strip()
                if not code:
                    continue
                imp = norm_imp(s.get("impact"))
                cur = stocks.get(code)
                if cur is None or IMP_RANK.get(imp, 9) < IMP_RANK.get(cur[2], 9):
                    stocks[code] = [code, clean(s.get("name"), 12), imp, clean(s.get("role"), 90), clean(s.get("impact"), 24) if imp == "其他" else ""]
        kind = "個股" if re.search(r"（\d{4}）題材與產業", topic) else ("事件" if topic.startswith("供需事件") else "產業")
        rows.append({"d": d.isoformat(), "t": topic, "k": kind, "st": meta.get("status") or j.get("status") or "", "ev": meta.get("evidence") or j.get("evidence") or "",
                     "hz": j.get("horizon", ""), "one": clean(j.get("one_line"), 150), "stocks": sorted(stocks.values(), key=lambda s: (IMP_RANK.get(s[2], 9), s[0]))})
    rows.sort(key=lambda r: (r["d"], r["t"]), reverse=True)
    return rows


# ───────────────────────── 進出場 ─────────────────────────
def build_trade():
    st = os.path.join(SNAP_MKT, "state")
    real = json.load(open(os.path.join(st, "trade/real.json"), encoding="utf-8"))
    paper = json.load(open(os.path.join(st, "trade/paper.json"), encoding="utf-8"))
    review = json.load(open(os.path.join(st, "trade/review_log.json"), encoding="utf-8"))
    cards = json.load(open(os.path.join(st, "cards_sent.json"), encoding="utf-8"))
    def in_window(v):
        try:
            return date.fromisoformat(str(v)[:10]) >= CUTOFF
        except ValueError:
            return False

    tc = []
    for k, v in cards.items():
        if k.startswith("trade:") and in_window(v):
            try:
                _, slot, topic = k.split(":", 2)
            except ValueError:
                continue
            tc.append({"d": v, "slot": slot, "t": topic})
    tc.sort(key=lambda r: (r["d"], r["slot"], r["t"]), reverse=True)
    kinds = {}
    for k, v in cards.items():
        if in_window(v):
            kinds.setdefault(v, {})
            kk = k.split(":")[0]
            kinds[v][kk] = kinds[v].get(kk, 0) + 1

    def cl(p):
        return {k: p.get(k) for k in ("code", "name", "contract", "mult", "qty", "qty0", "entry", "stop", "entry_date", "days", "exit", "exit_date", "pnl", "realized")}

    return {
        "real": {"capital": real["capital"], "equity": round(real["equity"], 1), "positions": [cl(p) for p in real.get("positions", [])], "closed": [cl(p) for p in real.get("closed", [])]},
        "paper": {"start": paper.get("start"), "capital": paper.get("capital"), "equity": paper.get("equity"), "positions": paper.get("positions", []),
                  "closed": paper.get("closed", []), "plan": paper.get("plan", []), "last_date": paper.get("last_date"), "regime": paper.get("regime")},
        "review": review.get("real", {}),
        "cards": tc,
        "kinds": kinds,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="把既有系統資料整理成「台股情報中心」頁面用的 JSON（唯讀）")
    ap.add_argument("--mkt", help="Market- main 快照目錄")
    ap.add_argument("--tw", help="TW-strong 台海期權資料分支快照目錄")
    ap.add_argument("--out", help="輸出目錄（預設 dashboard/data）")
    ap.add_argument("--anchor", help="日期窗的最後一天 YYYY-MM-DD；預設＝台北今天")
    ap.add_argument("--now", help="'YYYY-MM-DD HH:MM'（台北）；預設＝現在；只用來印在頁面上")
    ap.add_argument("--src", help="來源說明（JSON 物件；refresh.py 會傳各 repo 的 commit）")
    ap.add_argument("--vol", help="成交量補數字的來源目錄（volume_fetch.py 存的 <日期>.json；報告自己沒帶成交量欄的日子才用它補）")
    a = ap.parse_args(argv)
    now = datetime.strptime(a.now, "%Y-%m-%d %H:%M") if a.now else datetime.now(TPE).replace(tzinfo=None, second=0, microsecond=0)
    setup(a.mkt, a.tw, a.out, date.fromisoformat(a.anchor) if a.anchor else now.date(), a.vol)
    src = json.loads(a.src) if a.src else {}

    written, counts, latest = [], {}, {}

    def step(name, fn):
        """跑一組資料：失敗就記下來、不寫檔（頁面沿用上一次發布的舊檔）。"""
        try:
            return fn()
        except Exception as e:
            FAILED.append(name)
            warn(f"{name} 失敗：{type(e).__name__}: {e}")
            traceback.print_exc(limit=3, file=sys.stderr)
            return None

    def put(fname, obj, lines=True):
        (jdump_lines if lines else jdump)(os.path.join(OUT, fname), obj)
        written.append(fname)

    fut = step("futures", build_futures)
    if fut is not None:
        put("futures.json", fut)
        counts["futures"] = len(fut)
        latest["futures"] = max((r["d"] for r in fut if r["s"] == "day"), default=None)
    led = step("ledger", build_ledger)
    if led is not None:
        put("ledger.json", led)
        counts["ledger"] = len(led)
    rep = step("reports", build_reports)
    if rep is not None:
        picks, news, taiex = rep
        try:
            stress = build_stress()
        except Exception as e:           # 成交金額／漲跌家數缺了，加權指數頁只是少幾欄
            stress = {}
            warn(f"market_stress 略過：{type(e).__name__}: {e}")
        for r in taiex:
            r.update({k: v for k, v in stress.get(r["d"], {}).items()})
        news.sort(key=lambda r: (r["d"], r.get("sc") or 0), reverse=True)
        put("picks.json", picks)
        put("news.json", news)
        put("taiex.json", taiex)
        counts.update({"picks": len(picks), "news": len(news), "taiex": len(taiex)})
        latest["report"] = max((r["d"] for r in picks), default=None)
        latest["news"] = max((r["d"] for r in news), default=None)
    res = step("research", build_research)
    if res is not None:
        put("research.json", res)
        counts["research"] = len(res)
        latest["research"] = max((r["d"] for r in res), default=None)
    trd = step("trade", build_trade)
    if trd is not None:
        put("trade.json", trd, lines=False)
        counts["trade_cards"] = len(trd.get("cards", []))

    # 選股表有成交量的檔數（最近 5 個有報告的日子；refresh.py 印在 NOTE 裡）
    vol_stat = {d: VOL_STAT[d] for d in sorted(VOL_STAT)[-5:]}
    meta = {
        "built": now.strftime("%Y-%m-%d %H:%M"), "anchor": ANCHOR.isoformat(), "cutoff": CUTOFF.isoformat(), "fut_cutoff": FUT_CUTOFF.isoformat(),
        "counts": counts, "latest": latest, "files": written + ["meta.json"], "failed": FAILED, "warn": WARNINGS[:30], "src": src, "vol": vol_stat,
    }
    jdump(os.path.join(OUT, "meta.json"), meta)
    for fn in meta["files"]:
        print(f"{fn:14s} {os.path.getsize(os.path.join(OUT, fn)):>9,d} B")
    print("counts", json.dumps(counts, ensure_ascii=False), "latest", json.dumps(latest, ensure_ascii=False))
    if FAILED:
        print("FAILED groups:", ",".join(FAILED))
    return 0 if written else 1


if __name__ == "__main__":
    sys.exit(main())
