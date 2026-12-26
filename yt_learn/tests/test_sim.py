import math

import pytest
from helpers import ZERO, rule, sess

from yt_learn import market, sim

COSTS = sim.DEFAULT_COSTS


def test_bars_use_running_high_low_jumps():
    s = sess([100, 100, 100, 100], highs={2: 130}, lows={3: 70})
    bars = market.make_bars(s, 120)
    # 取樣價只有 100，但交易所高低在第 3、4 筆之間跳動 → 該根 K 的高低要看得到
    assert bars[0]["h"] == 100 and bars[1]["h"] == 130 and bars[1]["l"] == 70
    assert [b["n"] for b in bars] == [2, 2]


def test_first_bar_includes_pre_sample_extremes():
    # 第一筆取樣時交易所當日高低已是 120／80：開盤到第一筆之間有成交過，第一根 K 的高低要包含
    s = sess([100, 100], highs={0: 120}, lows={0: 80})
    b = market.make_bars(s, 120)[0]
    assert b["h"] == 120 and b["l"] == 80 and b["o"] == 100


def test_bars_split_at_flat_boundary():
    s = sess([100] * 12, step=60)
    flat = s["open_sec"] + 5 * 60
    bars = market.make_bars(s, 600, flat)
    assert [b["t"] for b in bars] == [s["open_sec"], flat]
    assert bars[0]["n"] == 5 and bars[1]["n"] == 7


def test_hold_long_costs_and_slippage():
    prices = [100 + i for i in range(40)]          # 每分鐘漲 1 點
    s = sess(prices)
    tr = sim.simulate(s, rule("hold", {"side": "long"}), dict(COSTS, slip_pts=1.0, stop_slip_pts=1.0))
    assert len(tr) == 1
    t = tr[0]
    # 第 1 根收完 → 第 2 根（i=1）開盤進場，raw=101，加滑價 1 點 → 102；09:30 那根（i=45 不存在，只有 40 筆）→ 資料結束，用最後收盤 139 減滑價 1
    assert t["raw_in"] == 101 and t["px_in"] == 102
    assert t["reason"] == "資料結束" and t["raw_out"] == 139 and t["px_out"] == 138
    assert t["pts"] == 36
    fee = 2 * 20.0
    tax = (102 + 138) * 10 * 0.00002
    assert math.isclose(t["cost"], fee + tax) and math.isclose(t["ntd"], 36 * 10 - fee - tax)


def test_orb_breakout_long_enters_next_bar_open_after_close_signal():
    # 區間 = 前 5 分鐘高低（100～102）；第 6 根收 105 突破 → 第 7 根開盤進場
    prices = [101, 100, 102, 101, 100, 105, 106, 107, 108, 109, 110, 111]
    s = sess(prices)
    tr = sim.simulate(s, rule("orb", {"range_min": 5}, flat_at="09:00", entry_until="08:58"), ZERO)
    assert len(tr) == 1 and tr[0]["dir"] == 1
    assert tr[0]["raw_in"] == 106                      # 第 7 根開盤（不是突破那根的 105）
    assert tr[0]["reason"] in ("時間到平倉", "資料結束")


def test_orb_short_and_fade_mode():
    prices = [101, 100, 102, 101, 100, 95, 94, 93, 92, 91, 90, 89]
    s = sess(prices)
    r = rule("orb", {"range_min": 5}, flat_at="09:00", entry_until="08:58")
    tr = sim.simulate(s, r, ZERO)
    assert len(tr) == 1 and tr[0]["dir"] == -1 and tr[0]["raw_in"] == 94 and tr[0]["pts"] > 0
    rf = rule("orb", {"range_min": 5, "mode": "fade"}, flat_at="09:00", entry_until="08:58")
    trf = sim.simulate(s, rf, ZERO)
    assert len(trf) == 1 and trf[0]["dir"] == 1 and trf[0]["pts"] < 0


def test_no_lookahead_future_does_not_change_past_entry():
    base = [101, 100, 102, 101, 100, 105, 106, 107, 108, 109, 110, 111]
    r = rule("orb", {"range_min": 5}, flat_at="09:00", entry_until="08:58")
    a = sim.simulate(sess(base), r, ZERO)[0]
    mutated = base[:7] + [50, 40, 30, 20, 10]           # 進場之後的未來整個改掉
    b = sim.simulate(sess(mutated), r, ZERO)[0]
    assert (a["t_in"], a["raw_in"], a["dir"]) == (b["t_in"], b["raw_in"], b["dir"])
    truncated = sim.simulate(sess(base[:8]), r, ZERO)[0]
    assert (truncated["t_in"], truncated["raw_in"]) == (a["t_in"], a["raw_in"])


def test_stop_intrabar_and_gap_through():
    # 進場價 106；停損 10 點 → 96。下一根最低 90（盤中穿越）→ 以 96 成交
    prices = [101, 100, 102, 101, 100, 105, 106, 100, 99, 98, 97, 96]
    r = rule("orb", {"range_min": 5}, stop_pts=10, flat_at="09:00", entry_until="08:58")
    s = sess(prices, lows={7: 90})
    t = sim.simulate(s, r, ZERO)[0]
    assert t["reason"] == "停損" and t["raw_out"] == 96 and t["pts"] == -10
    # 跳空：下一根直接開在 80 → 以開盤 80 成交（比停損價更差）
    s2 = sess([101, 100, 102, 101, 100, 105, 106, 80, 79, 78, 77, 76])
    t2 = sim.simulate(s2, r, ZERO)[0]
    assert t2["reason"] == "停損" and t2["raw_out"] == 80 and t2["pts"] == -26
    # 停損要多吃一份 stop_slip
    t3 = sim.simulate(s, r, dict(ZERO, slip_pts=1.0, stop_slip_pts=2.0))[0]
    # 停損距離從「含滑價的成交價 107」算起 → 停損價 97；被動出場吃滑價 1 + 額外 2 → 94
    assert t3["px_in"] == 107 and t3["px_out"] == 94 and t3["pts"] == -13


def test_take_profit_limit_no_slip_and_stop_first_when_both():
    prices = [101, 100, 102, 101, 100, 105, 106, 107, 108, 109, 110, 111]
    r = rule("orb", {"range_min": 5}, tp_pts=5, flat_at="09:00", entry_until="08:58")
    t = sim.simulate(sess(prices, highs={7: 120}), r, dict(ZERO, slip_pts=1.0))[0]
    assert t["reason"] == "停利" and t["px_in"] == 107 and t["px_out"] == 112 and t["pts"] == 5
    both = rule("orb", {"range_min": 5}, tp_pts=5, stop_pts=5, flat_at="09:00", entry_until="08:58")
    t2 = sim.simulate(sess(prices, highs={7: 120}, lows={7: 90}), both, ZERO)[0]
    assert t2["reason"] == "停損"                      # 同一根都碰到 → 停損先


def test_trailing_stop_follows_best_price():
    prices = [101, 100, 102, 101, 100, 105, 106, 110, 120, 118, 100, 90]
    r = rule("orb", {"range_min": 5}, trail_pts=8, flat_at="09:00", entry_until="08:58")
    t = sim.simulate(sess(prices), r, ZERO)[0]
    # 進場 106（第 7 根開盤）；最高 120 → 移動停利線 112；118 那根沒破；下一根開 100 < 112 → 以開盤價 100 成交
    assert t["reason"] == "移動停利" and t["raw_in"] == 106 and t["raw_out"] == 100


def test_time_exit_at_flat_bar_and_entry_window():
    prices = [100 + (i % 3) for i in range(60)]
    s = sess(prices)
    t = sim.simulate(s, rule("hold", {"side": "long"}, flat_at="09:00", entry_until="08:50"), ZERO)
    assert len(t) == 1 and t[0]["reason"] == "時間到平倉" and t[0]["t_out"] == s["open_sec"] + 15 * 60
    # 進場窗口關了就不進場
    none = sim.simulate(s, rule("hold", {"side": "long"}, flat_at="09:00", entry_until="08:45"), ZERO)
    assert none == []


def test_allow_flags_and_max_entries():
    prices = [101, 100, 102, 101, 100, 105, 106, 107, 108, 109, 110, 111]
    r = rule("orb", {"range_min": 5}, allow_long=False, flat_at="09:00", entry_until="08:58")
    assert sim.simulate(sess(prices), r, ZERO) == []
    # 來回突破：reverse=True 會反手；max_entries=1 只准進一次
    zig = [101, 100, 102, 101, 100, 105, 106, 107, 95, 94, 93, 92]
    rr = rule("orb", {"range_min": 5, "reverse": True}, max_entries=2, flat_at="09:00", entry_until="08:58")
    assert [t["dir"] for t in sim.simulate(sess(zig), rr, ZERO)] == [1, -1]
    r1 = rule("orb", {"range_min": 5, "reverse": True}, max_entries=1, flat_at="09:00", entry_until="08:58")
    assert [t["dir"] for t in sim.simulate(sess(zig), r1, ZERO)] == [1]


def test_stop_out_does_not_reenter_on_same_signal():
    # 做多被停損後，策略「意見」沒變（仍是 +1），不能立刻再進場
    prices = [101, 100, 102, 101, 100, 105, 106, 90, 91, 92, 93, 94]
    r = rule("orb", {"range_min": 5}, stop_pts=5, max_entries=5, flat_at="09:00", entry_until="08:58")
    assert len(sim.simulate(sess(prices), r, ZERO)) == 1
