import math

import pytest
from helpers import ZERO, rule, sess

from yt_learn import backtest as bt
from yt_learn import families, sim

PROTO = bt.load_protocol()


def T(key, ntd, d=1, pts=None, cost=0.0):
    return {"key": key, "date": key[:10], "session": "day", "dir": d, "ntd": ntd, "pts": ntd / 10 if pts is None else pts,
            "cost": cost, "raw_in": 100.0, "raw_out": 100.0 + ntd / 10 * d}


def test_summarize_pf_mdd_winrate():
    tr = [T("a", 100), T("b", -50), T("c", 200), T("d", -300), T("e", 10)]
    s = bt.summarize(tr)
    assert s["n_trades"] == 5 and s["net_ntd"] == -40
    assert math.isclose(s["pf"], 310 / 350) and math.isclose(s["win_rate"], 0.6)
    assert s["mdd_ntd"] == -300 + 0 - 0 or math.isclose(s["mdd_ntd"], -300)   # 峰值 250 → 谷底 -50：回落 300
    assert bt.summarize([T("a", 5)])["pf"] is None and bt.summarize([])["n_trades"] == 0


def test_mdd_peak_to_trough():
    assert bt._mdd([100, -50, -60, 30, 20]) == -110
    assert bt._mdd([-10, -10]) == -20 and bt._mdd([]) == 0


def test_daily_nets_and_bootstrap_is_deterministic():
    tr = [T("a", 100), T("a", 20), T("c", -30)]
    assert bt.daily_nets(tr, ["a", "b", "c"]) == [120.0, 0.0, -30.0]
    xs = [100.0, -20.0, 50.0, 30.0, -10.0, 80.0, 60.0, 20.0]
    a = bt.bootstrap_ci(xs, 500, 0.9, 1)
    assert a == bt.bootstrap_ci(xs, 500, 0.9, 1) and a[0] < sum(xs) / len(xs) < a[1] and a[2] > 0
    assert bt.bootstrap_ci([5.0], 10, 0.9, 1) == (0.0, 0.0, None)


def test_neighbor_rules_halve_and_double_and_skip_zero():
    r = rule("orb", {"range_min": 15}, stop_pts=40)
    got = {(sec, k): v for (sec, k, v), _ in bt.neighbor_rules(r)}
    names = {(sec, k) for (sec, k, v), _ in bt.neighbor_rules(r)}
    assert ("params", "range_min") in names and ("exits", "stop_pts") in names
    assert ("exits", "tp_pts") not in names and ("params", "buffer_pts") not in names     # 0＝關閉
    vals = [v for (sec, k, v), _ in bt.neighbor_rules(r) if (sec, k) == ("params", "range_min")]
    assert sorted(vals) == [8, 30]


def fake(**kw):
    base = {"n_trades": 40, "n_days": 30, "net_ntd": 5000.0, "pf": 1.5, "ci_low": 10.0, "ci_high": 300.0,
            "first_part": {"net_ntd": 2000.0, "days": 18}, "second_part": {"net_ntd": 3000.0, "days": 12},
            "stress_net_ntd": 1000.0, "stress_slip_pts": 3.0, "neighbor_positive_share": 0.75,
            "same_dir_hold_ntd": 100.0, "best_hold_dir": 1,
            "forward": {"days": 12, "n_trades": 5, "net_ntd": 400.0, "frozen_at": "2026-12-26"}}
    base.update(kw)
    return base


def test_judge_tiers():
    assert bt.judge(fake(), PROTO)[0] == "candidate"
    # 沒有足夠的前瞻資料：最高只能到「待前瞻」；前瞻為負：降成觀察
    t, why = bt.judge(fake(forward={"days": 3, "n_trades": 1, "net_ntd": 50.0, "frozen_at": "2026-12-26"}), PROTO)
    assert t == "pending_forward" and "3 場" in why[0]
    assert bt.judge(fake(forward=None), PROTO)[0] == "pending_forward"
    t, why = bt.judge(fake(forward={"days": 12, "n_trades": 5, "net_ntd": -10.0, "frozen_at": "2026-12-26"}), PROTO)
    assert t == "watch" and "沒有延續" in why[0]
    assert bt.judge(fake(n_trades=0), PROTO)[0] == "inconclusive"
    t, why = bt.judge(fake(n_trades=12, net_ntd=-100.0), PROTO)
    assert t == "inconclusive" and "目前是賠的" in why[0]
    assert bt.judge(fake(net_ntd=-1.0), PROTO)[0] == "reject"
    assert bt.judge(fake(n_days=10), PROTO)[0] == "inconclusive"
    for patch, word in [({"pf": 1.1}, "PF"), ({"ci_low": -5.0}, "區間下限"), ({"second_part": {"net_ntd": -1.0, "days": 12}}, "後段"),
                        ({"stress_net_ntd": -1.0}, "滑價"), ({"neighbor_positive_share": 0.2}, "敏感"),
                        ({"same_dir_hold_ntd": 6000.0}, "市場漂移")]:
        t, why = bt.judge(fake(**patch), PROTO)
        assert t == "watch" and any(word in w for w in why), (patch, why)


def test_evaluate_end_to_end_on_synthetic_days():
    # 20 個一路上漲的日子：做多基準線每天賺；做空基準線每天賠
    sessions = [sess([100 + i for i in range(40)], date=f"2026-02-{d:02d}") for d in range(1, 21)]
    up = bt.evaluate(rule("hold", {"side": "long"}), sessions, PROTO, ZERO, frozen_at="2026-02-15")
    assert up["n_trades"] == 20 and up["n_days"] == 20 and up["net_ntd"] > 0
    assert up["forward"]["days"] == 5 and up["forward"]["n_trades"] == 5
    assert up["market_move_pts"] > 0 and up["first_part"]["days"] == 12 and up["second_part"]["days"] == 8
    assert up["best_hold_dir"] == 1 and up["same_dir_hold_ntd"] == up["hold_long_ntd"] > up["hold_short_ntd"]
    dn = bt.evaluate(rule("hold", {"side": "short"}), sessions, PROTO, ZERO)
    assert dn["net_ntd"] < 0 and bt.judge(dn, PROTO)[0] == "inconclusive"      # 20 筆 < 30
    # 同一組資料同一個種子 → 結果完全一樣
    again = bt.evaluate(rule("hold", {"side": "long"}), sessions, PROTO, ZERO, frozen_at="2026-02-15")
    assert (again["ci_low"], again["ci_high"], again["net_ntd"]) == (up["ci_low"], up["ci_high"], up["net_ntd"])


def test_skipped_sessions_are_reported_not_traded():
    bad = sess([100 + i for i in range(40)], date="2026-02-02")
    bad["quality"] = "最大缺口 718 秒"
    good = sess([100 + i for i in range(40)], date="2026-02-03")
    r = bt.evaluate(rule("hold", {"side": "long"}), [bad, good], PROTO, ZERO, extras=False)
    assert r["n_days"] == 1 and r["skipped"] == [("2026-02-02", "最大缺口 718 秒")]


def test_tested_log_counts_distinct_rules(tmp_path):
    p = tmp_path / "log.json"
    assert bt.update_tested_log(p, [("a", "h1"), ("b", "h2")], "x", "2026-12-26") == 2
    assert bt.update_tested_log(p, [("c", "h2"), ("d", "h3")], "x", "2026-12-27") == 3
