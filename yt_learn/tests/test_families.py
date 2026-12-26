import math

from helpers import ZERO, rule, sess

from yt_learn import families, sim

CTX = {"open_sec": 31500, "prev_close": 100.0, "prev_high": 110.0, "prev_low": 90.0}


def feed(name, params, closes, ctx=None, t0=31500, step=60, highs=None, lows=None):
    r, e = families.normalize_rule({"family": name, "params": params})
    assert not e, e
    st = families.build(name, r["params"], dict(CTX, **(ctx or {})))
    out = []
    for i, c in enumerate(closes):
        h = (highs or {}).get(i, c)
        l = (lows or {}).get(i, c)
        out.append(st.on_bar({"t": t0 + i * step, "o": c, "h": max(c, h), "l": min(c, l), "c": c}))
    return out, st


def test_ma_cross_only_acts_on_the_cross_bar():
    closes = [10, 9, 8, 7, 6, 5, 6, 7, 8, 9, 10, 11, 10, 9, 8, 7]
    out, _ = feed("ma_cross", {"fast": 2, "slow": 4}, closes)
    assert out[:3] == [None, None, None]
    assert [x for x in out if x is not None] == [1, -1]                  # 往上交叉一次、往下交叉一次
    assert out.index(1) < out.index(-1)
    fade, _ = feed("ma_cross", {"fast": 2, "slow": 4, "mode": "fade"}, closes)
    assert [x for x in fade if x is not None] == [-1, 1]
    ema, _ = feed("ma_cross", {"fast": 2, "slow": 4, "ma_type": "ema"}, closes)
    assert [x for x in ema if x is not None][:1] == [1]


def test_bollinger_revert_and_breakout_and_flat_series():
    closes = [100] * 20 + [100, 100, 100, 130, 125, 120, 112, 105, 101]
    out, _ = feed("bollinger", {"n": 20, "k": 2.0}, closes)
    # 衝上外軌 → 反向做空；回到中軌附近 → 出場
    assert out[23] == -1 and 0 in out[24:]
    brk, _ = feed("bollinger", {"n": 20, "k": 2.0, "mode": "breakout"}, closes)
    assert brk[23] == 1
    flat, _ = feed("bollinger", {"n": 20}, [100] * 30)
    assert all(x is None for x in flat)                                   # 標準差 0 不動作


def test_rsi_matches_wilder_formula_and_modes():
    closes = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03, 45.61, 46.28, 46.28]
    out, st = feed("rsi", {"n": 14, "lo": 30, "hi": 70}, closes)
    ch = [b - a for a, b in zip(closes, closes[1:])]
    ag, al = sum(max(x, 0) for x in ch[:14]) / 14, sum(max(-x, 0) for x in ch[:14]) / 14
    assert math.isclose(st.last, 100 - 100 / (1 + ag / al), rel_tol=1e-9) and 70 < st.last < 71
    assert out[-1] == -1                                                   # >70：revert 做空
    mom, _ = feed("rsi", {"n": 14, "mode": "momentum"}, closes)
    assert mom[-1] == 1
    down, _ = feed("rsi", {"n": 5}, [100 - i for i in range(12)])
    assert 1 in down                                                      # 一路下跌 → RSI 很低 → revert 做多


def test_gap_fade_follow_and_fill_exit():
    # 前收 100；開 105（+5%）→ wait_min=2 之後決定
    closes = [105, 106, 107, 106, 104, 102, 99, 98]
    lows = {6: 99}
    fade, _ = feed("gap", {"wait_min": 2, "min_gap_pct": 1.0}, closes, lows=lows)
    assert fade[2] == -1 and fade[6] == 0 and fade[0] is None
    follow, _ = feed("gap", {"wait_min": 2, "min_gap_pct": 1.0, "mode": "follow"}, closes)
    assert follow[2] == 1
    small, _ = feed("gap", {"wait_min": 2, "min_gap_pct": 10.0}, closes)
    assert all(x is None for x in small)
    none_prev, _ = feed("gap", {}, closes, ctx={"prev_close": None})
    assert all(x is None for x in none_prev)


def test_prev_hl_breakout_fade_and_reverse():
    closes = [105, 109, 111, 112, 95, 89, 88]
    out, _ = feed("prev_hl", {}, closes)
    assert [x for x in out if x is not None] == [1]                      # reverse=False：只第一次
    rev, _ = feed("prev_hl", {"reverse": True}, closes)
    assert [x for x in rev if x is not None] == [1, -1]
    fade, _ = feed("prev_hl", {"mode": "fade"}, closes)
    assert [x for x in fade if x is not None] == [-1]
    none, _ = feed("prev_hl", {}, closes, ctx={"prev_high": None})
    assert all(x is None for x in none)


def test_orb_buffer_and_range_uses_highs_lows():
    # 區間高低用 K 棒的 h／l（不只收盤）：第 1 根最高 120 → 收 118 不算突破
    closes = [100, 101, 102, 103, 104, 118, 125]
    out, _ = feed("orb", {"range_min": 5}, closes, highs={0: 120})
    assert [x for x in out if x is not None] == [1] and out[6] == 1 and out[5] is None
    buf, _ = feed("orb", {"range_min": 5, "buffer_pts": 10}, closes, highs={0: 120})
    assert all(x is None for x in buf)                                    # 125 < 120 + 10


def test_hold_emits_once():
    out, _ = feed("hold", {"side": "short"}, [1, 2, 3])
    assert out == [-1, None, None]


def test_every_family_default_rule_is_valid_and_simulates():
    s = sess([100 + (i % 7) * 3 - (i % 5) for i in range(300)], prev_close=100.0, prev_high=110.0, prev_low=90.0)
    for fam in families.FAMILIES:
        r, e = families.normalize_rule({"family": fam, "exits": {"bar_min": 1, "flat_at": "13:00"}})
        assert not e, (fam, e)
        sim.simulate(s, r, ZERO)                                           # 不丟例外即可
