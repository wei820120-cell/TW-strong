"""測試用：手工造一場行情與規則。"""
from yt_learn import families
from yt_learn.market import DAY_OPEN

ZERO = {"slip_pts": 0.0, "stop_slip_pts": 0.0, "fee_per_side": 0.0, "tax_rate": 0.0, "mult": 10}


def sess(prices, step=60, date="2026-01-05", kind="day", highs=None, lows=None, prev_close=None, prev_high=None, prev_low=None):
    """prices：每個取樣的價；h／l 預設是價格的累計高低，可用 highs／lows 覆蓋（模擬取樣之間的極值）。"""
    from yt_learn.market import NIGHT_OPEN
    base = DAY_OPEN if kind == "day" else NIGHT_OPEN
    t = [base + i * step for i in range(len(prices))]
    h, l, hi, lo = [], [], -1e18, 1e18
    for i, p in enumerate(prices):
        hi, lo = max(hi, p), min(lo, p)
        if highs and highs.get(i) is not None:
            hi = max(hi, highs[i])
        if lows and lows.get(i) is not None:
            lo = min(lo, lows[i])
        h.append(hi)
        l.append(lo)
    return {"key": date, "date": date, "session": kind, "open_sec": base, "t": t, "p": list(map(float, prices)),
            "h": h, "l": l, "closes": [], "prev_close": prev_close, "prev_high": prev_high, "prev_low": prev_low, "quality": None}


def rule(family, params=None, **exits):
    exits.setdefault("bar_min", 1)
    exits.setdefault("flat_at", "09:30")
    exits.setdefault("entry_until", "09:25")
    r, errs = families.normalize_rule({"family": family, "params": params or {}, "exits": exits})
    assert not errs, errs
    return r
