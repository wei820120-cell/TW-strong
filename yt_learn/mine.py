"""逐字稿探勘：不連網、不用 LLM，只做兩件「幫人讀得快」的事。

1. 交易用語統計：哪些指標、進出場、風控、選擇權、籌碼、時間（日盤／夜盤…）詞被提了幾次、第一次在幾分幾秒。
2. 參數線索：「停損三十點」「20 日均線」「RSI 14」這種「關鍵字附近有數字」的片語，附時間戳，
   讓寫策略卡的人可以直接跳到那一句核對（自動字幕的數字常聽錯，一律要回頭看原句）。

這裡的輸出只是線索，不是策略；策略要寫成 cards/*.json 並用資料回測過才算數。
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

LEXICON: dict[str, list[str]] = {
    "指標": ["均線", "移動平均", "MA", "KD", "RSI", "MACD", "布林", "ATR", "乖離", "DMI", "成交量", "量能", "爆量", "量價",
            "VWAP", "均價", "開盤區間", "前高", "前低", "新高", "新低", "缺口", "跳空", "支撐", "壓力", "關卡", "W底", "M頭",
            "頭肩", "箱型", "三角收斂", "旗形", "通道", "趨勢線", "黃金交叉", "死亡交叉"],
    "進出場": ["突破", "跌破", "回測", "回檔", "反彈", "拉回", "追價", "抄底", "摸頭", "順勢", "逆勢", "背離", "做多", "做空",
            "多單", "空單", "加碼", "減碼", "攤平", "停損", "止損", "停利", "止盈", "移動停利", "分批", "進場", "出場", "平倉",
            "當沖", "留倉", "轉倉", "反手", "剝頭皮", "順勢單", "逆勢單"],
    "風控資金": ["資金控管", "風險報酬", "賺賠比", "勝率", "期望值", "槓桿", "保證金", "口數", "最大回落", "回撤", "滑價",
              "手續費", "本金", "爆倉", "斷頭", "單日虧損", "停損點"],
    "選擇權": ["選擇權", "買權", "賣權", "CALL", "PUT", "價差", "跨式", "勒式", "賣方", "買方", "權利金", "THETA", "DELTA",
            "GAMMA", "VEGA", "隱含波動", "IV", "結算", "週選", "月選", "價內", "價外", "鐵鷹", "蝴蝶", "比例價差", "避險"],
    "籌碼": ["三大法人", "外資", "投信", "自營商", "未平倉", "大額交易人", "散戶", "PCR", "最大痛點", "融資", "借券", "多空比"],
    "時間": ["日盤", "夜盤", "開盤", "收盤", "盤前", "盤中", "尾盤", "結算日", "週三", "週五", "月底", "假期", "跨夜"],
}

# 這些詞出現時，附近的數字會被當作「參數線索」（關鍵字 → 類別）
HINT_KW: list[tuple[str, str]] = [
    ("移動停利", "移動停利"), ("追蹤停損", "移動停利"), ("停損", "停損"), ("止損", "停損"), ("停利", "停利"), ("止盈", "停利"),
    ("加碼", "加碼"), ("減碼", "減碼"), ("均線", "均線"), ("移動平均", "均線"), ("RSI", "RSI"), ("KD", "KD"), ("MACD", "MACD"),
    ("布林", "布林"), ("ATR", "ATR"), ("開盤區間", "開盤區間"), ("開盤", "開盤"), ("突破", "突破"), ("跌破", "突破"),
    ("缺口", "缺口"), ("跳空", "缺口"), ("口數", "口數"), ("槓桿", "槓桿"), ("保證金", "保證金"), ("本金", "資金"),
    ("風險報酬", "風報比"), ("賺賠比", "風報比"), ("勝率", "勝率"), ("滑價", "滑價"), ("分K", "K棒週期"), ("分鐘", "K棒週期"),
    ("日K", "K棒週期"), ("MA", "均線"),
]

_CN = {"零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNIT = {"十": 10, "百": 100, "千": 1000}
_CN_CHARS = "".join(list(_CN) + list(_CN_UNIT) + ["萬", "万"])
_N = rf"(?:\d+(?:\.\d+)?|[{_CN_CHARS}]+)"
_UNITS = r"(?P<unit>點|点|%|％|趴|口|分鐘|分K|分k|日K|倍|根|天|日線|日均|日)"
_TOKEN = re.compile(rf"(?:百分之(?P<pnum>{_N})|(?P<num>{_N})\s?{_UNITS})")
_IND = [
    ("均線", re.compile(r"(?:(?<![A-Za-z])(?:MA|SMA|EMA)\s?(\d{1,3})|(\d{1,3})\s?(?:日均線|日均|MA|日線))", re.I)),
    ("RSI", re.compile(r"RSI\s?[（(]?\s?(\d{1,2})", re.I)),
    ("布林", re.compile(r"布林[^0-9一二兩三四五六七八九十]{0,6}(\d{1,3})")),
]


def cn_to_number(s: str):
    """中文數字或阿拉伯數字 → 數值；解析不了回 None。支援「十五、三十、二百五十、一千二、兩萬三、一萬五千」。"""
    s = (s or "").strip()
    if not s:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", s):
        v = float(s)
        return int(v) if v.is_integer() else v
    total, section, num, last_unit = 0, 0, 0, 0
    for ch in s:
        if ch in _CN:
            num = _CN[ch]
        elif ch in _CN_UNIT:
            if num == 0 and ch == "十":
                num = 1
            section += num * _CN_UNIT[ch]
            last_unit, num = _CN_UNIT[ch], 0
        elif ch in "萬万":
            section += num
            total += (section or 1) * 10000
            section, num, last_unit = 0, 0, 10000
        else:
            return None
    if num:
        if last_unit >= 100 and not re.search(r"[十]$", s):
            section += num * (last_unit // 10)        # 一千二＝1200、兩萬三＝23000
        else:
            section += num
    return total + section


def _norm(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "")


def count_terms(text: str) -> dict:
    t = _norm(text).upper()
    out: dict[str, dict[str, int]] = {}
    for cat, words in LEXICON.items():
        got = {}
        for w in words:
            ww = _norm(w).upper()
            if re.fullmatch(r"[A-Z0-9]+", ww):
                n = len(re.findall(rf"(?<![A-Z0-9]){re.escape(ww)}(?![A-Z0-9])", t))
            else:
                n = t.count(ww)
            if n:
                got[w] = n
        if got:
            out[cat] = dict(sorted(got.items(), key=lambda kv: -kv[1]))
    return out


def _windows(segs: list[dict], width: int = 3):
    """連續 width 段字幕合起來掃，避免「停損設」「三十點」被字幕換行切開；時間記第一段。"""
    for i in range(len(segs)):
        chunk = segs[i:i + width]
        yield segs[i]["s"], "".join(x["t"] for x in chunk)


def param_hints(segs: list[dict], radius: int = 14, cap: int = 300) -> list[dict]:
    hints, seen = [], set()
    for t0, raw in _windows(segs):
        txt = _norm(raw)
        for m in _TOKEN.finditer(txt):
            num = cn_to_number(m.group("pnum") or m.group("num") or "")
            if num is None:
                continue
            unit = "%" if m.group("pnum") else m.group("unit")
            lo, hi = max(0, m.start() - radius), min(len(txt), m.end() + radius)
            ctx = txt[lo:hi]
            best, best_d = None, 10 ** 6
            for kw, cat in HINT_KW:
                for km in re.finditer(re.escape(kw), ctx, re.I):
                    d = min(abs(km.start() + lo - m.start()), abs(km.end() + lo - m.end()))
                    if d < best_d:
                        best, best_d = cat, d
            if best is None or unit in ("日",) and best not in ("均線", "K棒週期"):
                continue
            key = (best, num, unit, int((t0 or 0) // 20))
            if key in seen:
                continue
            seen.add(key)
            hints.append({"t": t0, "kw": best, "num": num, "unit": unit, "text": ctx.strip()})
        for kw, rx in _IND:
            for m in rx.finditer(txt):
                nums = [g for g in m.groups() if g]
                if not nums:
                    continue
                key = (kw, int(nums[0]), "指標參數", int((t0 or 0) // 20))
                if key in seen:
                    continue
                seen.add(key)
                lo, hi = max(0, m.start() - radius), min(len(txt), m.end() + radius)
                hints.append({"t": t0, "kw": kw, "num": int(nums[0]), "unit": "指標參數", "text": txt[lo:hi].strip()})
    return hints[:cap]


def first_times(segs: list[dict], terms: dict) -> dict:
    """每個出現過的詞第一次出現的秒數（人要跳去看時用）。"""
    want = [w for cat in terms.values() for w in cat]
    got = {}
    for sg in segs:
        t = _norm(sg["t"]).upper()
        for w in want:
            if w not in got and _norm(w).upper() in t:
                got[w] = sg["s"]
    return got


def mine_transcript(rec: dict) -> dict:
    segs = rec.get("segments") or []
    text = "".join(s["t"] for s in segs)
    terms = count_terms(text)
    return {
        "id": rec.get("id"), "title": rec.get("title", ""), "lang": rec.get("lang", ""), "kind": rec.get("kind", ""),
        "chars": len(text), "terms": terms, "first_at": first_times(segs, terms), "hints": param_hints(segs),
        "caveat": "自動字幕的數字與專有名詞常聽錯；線索只用來跳到原句核對，不能直接當策略參數。",
    }


def mine_all(tr_dir: Path, out_dir: Path, only: str | None = None) -> list[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    done = []
    for f in sorted(Path(tr_dir).glob("*.json")):
        if only and f.stem != only:
            continue
        rec = json.loads(f.read_text(encoding="utf-8"))
        res = mine_transcript(rec)
        (out_dir / f.name).write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        done.append(f.stem)
    return done
