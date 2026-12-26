"""回測模擬器：一場（日盤或夜盤）一場地跑，回傳這一場的所有交易。

成交假設（保守、不偷看未來）：
- 策略在「K 棒收完」才決定；單子在「下一根開盤」成交（開盤價 ± 滑價）。
- 停損／移動停利／停利是掛著的單，用該根 K 的高低點判斷；同一根 K 同時碰到停損與停利，算停損先。
  開盤就跳空越過停損價，用開盤價成交（比停損價更差）。
- 成本：每口單邊手續費 + 期交稅（成交金額 × 十萬分之二）；滑價以點數計，停損另加一份（沿用回測台引擎的設定）。
"""
from __future__ import annotations

from . import families
from .market import DEFAULT_FLAT, clock_to_sec, make_bars

DEFAULT_COSTS = {"mult": 10, "fee_per_side": 20.0, "tax_rate": 0.00002, "slip_pts": 1.0, "stop_slip_pts": 1.0}


def _dist(pts: float, pct: float, price: float) -> float:
    return float(pts or 0) + price * float(pct or 0) / 100.0


def simulate(sess: dict, rule: dict, costs: dict | None = None) -> list[dict]:
    """rule 要先經過 families.normalize_rule。回傳交易清單（可能是空的）。"""
    c = dict(DEFAULT_COSTS, **(costs or {}))
    ex, kind = rule["exits"], sess["session"]
    bar_sec = int(ex["bar_min"]) * 60
    flat_sec = clock_to_sec(ex["flat_at"] or DEFAULT_FLAT[kind], kind)
    ef = clock_to_sec(ex["entry_from"], kind) if ex["entry_from"] else sess["open_sec"]
    eu = clock_to_sec(ex["entry_until"], kind) if ex["entry_until"] else flat_sec - 1800
    bars = make_bars(sess, bar_sec, flat_sec)
    if not bars:
        return []
    ctx = {"session": kind, "date": sess["date"], "open_sec": sess["open_sec"], "prev_close": sess.get("prev_close"),
           "prev_high": sess.get("prev_high"), "prev_low": sess.get("prev_low"), "bar_sec": bar_sec, "flat_sec": flat_sec}
    strat = families.build(rule["family"], rule["params"], ctx)
    mult, slip, sslip = c["mult"], c["slip_pts"], c["stop_slip_pts"]
    trades: list[dict] = []
    st = {"pos": 0, "px": 0.0, "raw": 0.0, "best": 0.0, "t": 0, "stop": 0.0, "tp": 0.0, "trail": 0.0, "entries": 0}

    def close(raw: float, t: int, reason: str, extra_slip: float = 0.0, limit: bool = False):
        d = st["pos"]
        px = raw - d * (0.0 if limit else slip + extra_slip)      # 掛單（停利）成交不吃滑價
        pts = d * (px - st["px"])
        cost = 2 * c["fee_per_side"] + (st["px"] + px) * mult * c["tax_rate"]
        trades.append({"key": sess["key"], "date": sess["date"], "session": kind, "dir": d, "t_in": st["t"], "t_out": t,
                       "px_in": st["px"], "px_out": px, "raw_in": st["raw"], "raw_out": raw,
                       "pts": pts, "cost": cost, "ntd": pts * mult - cost, "reason": reason})
        st["pos"] = 0

    def open_(d: int, raw: float, t: int):
        px = raw + d * slip
        st.update(pos=d, px=px, raw=raw, best=px, t=t, entries=st["entries"] + 1,
                  stop=_dist(ex["stop_pts"], ex["stop_pct"], px), tp=_dist(ex["tp_pts"], ex["tp_pct"], px),
                  trail=_dist(ex["trail_pts"], ex["trail_pct"], px))

    def protective(bar):
        d = st["pos"]
        lv = None
        if st["stop"]:
            lv = st["px"] - d * st["stop"]
        if st["trail"]:
            tl = st["best"] - d * st["trail"]
            lv = tl if lv is None else (max(lv, tl) if d > 0 else min(lv, tl))
        if lv is not None and ((d > 0 and bar["l"] <= lv) or (d < 0 and bar["h"] >= lv)):
            raw = min(bar["o"], lv) if d > 0 else max(bar["o"], lv)
            close(raw, bar["t"], "停損" if lv == st["px"] - d * st["stop"] or not st["trail"] else "移動停利", sslip)
            return
        if st["tp"]:
            tp = st["px"] + d * st["tp"]
            if (d > 0 and bar["h"] >= tp) or (d < 0 and bar["l"] <= tp):
                raw = max(bar["o"], tp) if d > 0 else min(bar["o"], tp)
                close(raw, bar["t"], "停利", limit=True)
                return
        st["best"] = max(st["best"], bar["h"]) if d > 0 else min(st["best"], bar["l"])

    pending, last_tgt = None, None
    for bar in bars:
        if pending is not None:
            tgt, pending = pending, None
            if tgt != st["pos"]:
                if st["pos"] != 0:
                    close(bar["o"], bar["t"], "訊號出場")
                allowed = (tgt > 0 and ex["allow_long"]) or (tgt < 0 and ex["allow_short"])
                if tgt != 0 and allowed and st["entries"] < ex["max_entries"] and ef <= bar["t"] < eu:
                    open_(tgt, bar["o"], bar["t"])
        if bar["t"] >= flat_sec:
            if st["pos"] != 0:
                close(bar["o"], bar["t"], "時間到平倉")
            break
        if st["pos"] != 0:
            protective(bar)
        tgt = strat.on_bar(bar)
        if tgt is not None and tgt != last_tgt:
            last_tgt, pending = tgt, tgt
    else:
        if st["pos"] != 0:
            close(bars[-1]["c"], bars[-1]["t"], "資料結束")
    return trades
