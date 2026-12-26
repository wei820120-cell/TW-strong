"""策略族：把影片裡常見的規則寫成「參數化的規則家族」，策略卡只要選家族＋填參數就能回測。

每個家族是一個小類別：on_bar(bar) 在「一根 K 收完之後」被呼叫，只看得到這根與之前的資料（不會偷看未來）。
回傳 +1／-1（想持有的方向）、0（想空手）、None（沒意見）。模擬器只在「意見改變」時動作，並在下一根開盤成交。
新增家族＝在 FAMILIES 加一筆（類別＋參數規格＋說明），並補一個測試。
"""
from __future__ import annotations

import math


def _pts(dist_pts: float, dist_pct: float, price: float) -> float:
    return float(dist_pts or 0) + price * float(dist_pct or 0) / 100.0


class ORB:
    """開盤區間突破：開盤後 range_min 分鐘的高低點當區間，之後收盤價突破（或 fade＝反向做）。"""

    def __init__(self, p, ctx):
        self.p, self.range_end = p, ctx["open_sec"] + int(p["range_min"]) * 60
        self.hi = self.lo = None
        self.state = 0

    def on_bar(self, bar):
        if bar["t"] < self.range_end:
            self.hi = bar["h"] if self.hi is None else max(self.hi, bar["h"])
            self.lo = bar["l"] if self.lo is None else min(self.lo, bar["l"])
            return None
        if self.hi is None:
            return None
        buf = _pts(self.p["buffer_pts"], self.p["buffer_pct"], bar["c"])
        up, dn = bar["c"] > self.hi + buf, bar["c"] < self.lo - buf
        if not (up or dn):
            return None
        sig = 1 if up else -1
        if self.p["mode"] == "fade":
            sig = -sig
        if self.state == 0 or (self.p["reverse"] and sig != self.state):
            self.state = sig
            return sig
        return None


class MACross:
    """均線交叉：快線上穿慢線做多、下穿做空（trend）；fade 反過來。只在「交叉那根」動作。"""

    def __init__(self, p, ctx):
        self.p, self.c, self.prev = p, [], 0
        self.ef = self.es = None

    @staticmethod
    def _ema(prev, x, n):
        k = 2.0 / (n + 1)
        return x if prev is None else prev + k * (x - prev)

    def _ma(self, n):
        return sum(self.c[-n:]) / n

    def on_bar(self, bar):
        self.c.append(bar["c"])
        f, s = int(self.p["fast"]), int(self.p["slow"])
        if self.p["ma_type"] == "ema":
            self.ef, self.es = self._ema(self.ef, bar["c"], f), self._ema(self.es, bar["c"], s)
            if len(self.c) < s:
                return None
            fm, sm = self.ef, self.es
        else:
            if len(self.c) < s:
                return None
            fm, sm = self._ma(f), self._ma(s)
        sign = (fm > sm) - (fm < sm)
        out = None
        if sign != 0 and self.prev != 0 and sign != self.prev:
            out = sign if self.p["mode"] == "trend" else -sign
        if sign != 0:
            self.prev = sign
        return out


class Bollinger:
    """布林通道：revert＝碰到外軌反向做、回到中軌出場；breakout＝突破外軌順勢、跌回中軌出場。"""

    def __init__(self, p, ctx):
        self.p, self.c, self.state = p, [], 0

    def on_bar(self, bar):
        n = int(self.p["n"])
        self.c.append(bar["c"])
        if len(self.c) < n:
            return None
        w = self.c[-n:]
        mid = sum(w) / n
        sd = math.sqrt(sum((x - mid) ** 2 for x in w) / n)
        up, lo, c = mid + self.p["k"] * sd, mid - self.p["k"] * sd, bar["c"]
        if sd == 0:
            return None
        rev = self.p["mode"] == "revert"
        if self.state == 0:
            if c > up:
                self.state = -1 if rev else 1
                return self.state
            if c < lo:
                self.state = 1 if rev else -1
                return self.state
            return None
        if (self.state == 1 and c >= mid and rev) or (self.state == -1 and c <= mid and rev):
            self.state = 0
            return 0
        if (self.state == 1 and c <= mid and not rev) or (self.state == -1 and c >= mid and not rev):
            self.state = 0
            return 0
        return None


class RSI:
    """RSI（Wilder）：revert＝低於 lo 做多、高於 hi 做空、回到 50 出場；momentum＝反過來順勢。"""

    def __init__(self, p, ctx):
        self.p, self.prev, self.ag, self.al, self.k, self.state = p, None, 0.0, 0.0, 0, 0
        self.gains, self.losses = [], []

    def on_bar(self, bar):
        c, n = bar["c"], int(self.p["n"])
        if self.prev is None:
            self.prev = c
            return None
        d, self.prev = c - self.prev, c
        g, l = max(d, 0.0), max(-d, 0.0)
        self.k += 1
        if self.k <= n:
            self.gains.append(g)
            self.losses.append(l)
            if self.k < n:
                return None
            self.ag, self.al = sum(self.gains) / n, sum(self.losses) / n
        else:
            self.ag, self.al = (self.ag * (n - 1) + g) / n, (self.al * (n - 1) + l) / n
        rsi = 100.0 if self.al == 0 else 100.0 - 100.0 / (1.0 + self.ag / self.al)
        self.last = rsi
        rev = self.p["mode"] == "revert"
        if self.state == 0:
            if rsi < self.p["lo"]:
                self.state = 1 if rev else -1
                return self.state
            if rsi > self.p["hi"]:
                self.state = -1 if rev else 1
                return self.state
            return None
        if rev and ((self.state == 1 and rsi >= 50) or (self.state == -1 and rsi <= 50)):
            self.state = 0
            return 0
        if not rev and ((self.state == 1 and rsi < 50) or (self.state == -1 and rsi > 50)):
            self.state = 0
            return 0
        return None


class Gap:
    """開盤缺口：開盤價與前一場收盤差達門檻，等 wait_min 分鐘後 fade（賭回補）或 follow（順著缺口）。"""

    def __init__(self, p, ctx):
        self.p, self.ctx, self.day_open, self.done, self.state = p, ctx, None, False, 0

    def on_bar(self, bar):
        pc = self.ctx.get("prev_close")
        if pc is None:
            return None
        if self.day_open is None:
            self.day_open = bar["o"]
        if self.state != 0 and self.p["fill_exit"]:
            if (self.state == 1 and bar["h"] >= pc) or (self.state == -1 and bar["l"] <= pc):
                self.state = 0
                return 0
        if self.done or bar["t"] < self.ctx["open_sec"] + int(self.p["wait_min"]) * 60:
            return None
        self.done = True
        gap = self.day_open - pc
        if abs(gap) < _pts(self.p["min_gap_pts"], self.p["min_gap_pct"], pc):
            return None
        d = 1 if gap > 0 else -1
        self.state = -d if self.p["mode"] == "fade" else d
        return self.state


class PrevHL:
    """突破前一場高低點：收盤價站上前高做多、跌破前低做空（fade 反向）。"""

    def __init__(self, p, ctx):
        self.p, self.ctx, self.state = p, ctx, 0

    def on_bar(self, bar):
        ph, pl = self.ctx.get("prev_high"), self.ctx.get("prev_low")
        if ph is None or pl is None:
            return None
        buf = _pts(self.p["buffer_pts"], self.p["buffer_pct"], bar["c"])
        up, dn = bar["c"] > ph + buf, bar["c"] < pl - buf
        if not (up or dn):
            return None
        sig = 1 if up else -1
        if self.p["mode"] == "fade":
            sig = -sig
        if self.state == 0 or (self.p["reverse"] and sig != self.state):
            self.state = sig
            return sig
        return None


class Hold:
    """基準線：進場時間一到就單向持有到平倉時間（用來看這段期間市場本身漲跌，不是策略）。"""

    def __init__(self, p, ctx):
        self.p, self.sent = p, False

    def on_bar(self, bar):
        if self.sent:
            return None
        self.sent = True
        return 1 if self.p["side"] == "long" else -1


def _i(default, lo, hi):
    return {"type": "int", "default": default, "min": lo, "max": hi}


def _f(default, lo, hi):
    return {"type": "float", "default": default, "min": lo, "max": hi}


def _s(default, choices):
    return {"type": "str", "default": default, "choices": choices}


def _b(default):
    return {"type": "bool", "default": default}


FAMILIES: dict[str, dict] = {
    "orb": {"cls": ORB, "doc": "開盤區間突破（或反向 fade）",
            "params": {"range_min": _i(15, 1, 180), "buffer_pts": _f(0, 0, 2000), "buffer_pct": _f(0, 0, 5),
                       "mode": _s("breakout", ["breakout", "fade"]), "reverse": _b(False)}},
    "ma_cross": {"cls": MACross, "doc": "均線交叉（SMA／EMA；trend 順勢、fade 反向）",
                 "params": {"fast": _i(5, 2, 200), "slow": _i(20, 3, 400), "ma_type": _s("sma", ["sma", "ema"]),
                            "mode": _s("trend", ["trend", "fade"])}},
    "bollinger": {"cls": Bollinger, "doc": "布林通道（revert 回歸、breakout 突破）",
                  "params": {"n": _i(20, 5, 200), "k": _f(2.0, 0.5, 4.0), "mode": _s("revert", ["revert", "breakout"])}},
    "rsi": {"cls": RSI, "doc": "RSI（revert 超買超賣反向、momentum 順勢）",
            "params": {"n": _i(14, 2, 100), "lo": _f(30, 1, 49), "hi": _f(70, 51, 99), "mode": _s("revert", ["revert", "momentum"])}},
    "gap": {"cls": Gap, "doc": "開盤缺口（fade 賭回補、follow 順著缺口）",
            "params": {"min_gap_pts": _f(0, 0, 5000), "min_gap_pct": _f(0.5, 0, 10), "wait_min": _i(5, 0, 120),
                       "mode": _s("fade", ["fade", "follow"]), "fill_exit": _b(True)}},
    "prev_hl": {"cls": PrevHL, "doc": "突破前一場高低點（或反向 fade）",
                "params": {"buffer_pts": _f(0, 0, 2000), "buffer_pct": _f(0, 0, 5), "mode": _s("breakout", ["breakout", "fade"]),
                           "reverse": _b(False)}},
    "hold": {"cls": Hold, "doc": "基準線：單向持有到平倉時間（不是策略）", "params": {"side": _s("long", ["long", "short"])}},
}

EXIT_SPEC: dict[str, dict] = {
    "bar_min": _i(5, 1, 60), "entry_from": {"type": "clock", "default": None}, "entry_until": {"type": "clock", "default": None},
    "flat_at": {"type": "clock", "default": None},
    "stop_pts": _f(0, 0, 5000), "stop_pct": _f(0, 0, 20), "tp_pts": _f(0, 0, 10000), "tp_pct": _f(0, 0, 50),
    "trail_pts": _f(0, 0, 5000), "trail_pct": _f(0, 0, 20),
    "max_entries": _i(2, 1, 20), "allow_long": _b(True), "allow_short": _b(True),
}


def _clock_ok(v) -> bool:
    if v is None:
        return True
    try:
        h, m = str(v).split(":")
        return 0 <= int(h) < 24 and 0 <= int(m) < 60
    except ValueError:
        return False


def _norm(spec: dict, given: dict | None, where: str) -> tuple[dict, list[str]]:
    given = dict(given or {})
    out, errs = {}, []
    for k in given:
        if k not in spec:
            errs.append(f"{where}：沒有這個參數「{k}」（可用：{'、'.join(spec)}）")
    for k, sp in spec.items():
        v = given.get(k, sp["default"])
        t = sp["type"]
        if t == "clock":
            if not _clock_ok(v):
                errs.append(f"{where}.{k}：時間要寫成 HH:MM")
        elif t == "bool":
            if not isinstance(v, bool):
                errs.append(f"{where}.{k}：要是 true／false")
        elif t == "str":
            if v not in sp["choices"]:
                errs.append(f"{where}.{k}：只能是 {sp['choices']}")
        else:
            ok_type = isinstance(v, (int, float)) and not isinstance(v, bool)
            if not ok_type:
                errs.append(f"{where}.{k}：要是數字")
            else:
                if t == "int" and float(v) != int(v):
                    errs.append(f"{where}.{k}：要是整數")
                elif not (sp["min"] <= v <= sp["max"]):
                    errs.append(f"{where}.{k}：範圍 {sp['min']}～{sp['max']}")
                else:
                    v = int(v) if t == "int" else float(v)
        out[k] = v
    return out, errs


def normalize_rule(rule: dict) -> tuple[dict | None, list[str]]:
    """檢查並補齊預設值；回傳 (規則, 錯誤清單)。"""
    errs: list[str] = []
    if not isinstance(rule, dict):
        return None, ["rule 必須是物件"]
    fam = rule.get("family")
    if fam not in FAMILIES:
        return None, [f"rule.family 不認得「{fam}」（可用：{'、'.join(FAMILIES)}）"]
    params, e1 = _norm({k: v for k, v in FAMILIES[fam]["params"].items()}, rule.get("params"), "rule.params")
    exits, e2 = _norm(EXIT_SPEC, rule.get("exits"), "rule.exits")
    errs += e1 + e2
    sess = rule.get("session", "day")
    if sess not in ("day", "night", "both"):
        errs.append("rule.session 只能是 day／night／both")
    if fam == "ma_cross" and not errs and params["fast"] >= params["slow"]:
        errs.append("rule.params：fast 必須小於 slow")
    if fam == "rsi" and not errs and params["lo"] >= params["hi"]:
        errs.append("rule.params：lo 必須小於 hi")
    if errs:
        return None, errs
    return {"family": fam, "params": params, "exits": exits, "session": sess}, []


def build(fam: str, params: dict, ctx: dict):
    return FAMILIES[fam]["cls"](params, ctx)
