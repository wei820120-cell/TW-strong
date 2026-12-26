"""評估：把一張策略卡的規則跑過所有場次，算成績、檢查穩定度與可能的假象，最後給判定等級。

判定等級（門檻在 protocol.json，先寫死再看結果）：
  reject        交易夠多但賠錢（或 PF<1）
  inconclusive  交易筆數／天數不夠，無法判斷賺賠（最常見）
  watch         賺錢，但至少有一項穩健性檢查沒過（原因會列出）
  pending_forward  回測的檢查全過，但凍結日之後的新資料還不夠多（前瞻驗證還沒有結果）
  candidate     回測全過，而且凍結日之後至少 min_forward_days 場的前瞻淨損益為正
                ——只代表「值得在回測台交叉驗證」，不是證明有優勢，更不是上線許可
只靠過去資料的回測，最高只能到「待前瞻」：參數在看結果前就凍結，之後新進的資料才算數。
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import random
from pathlib import Path

from . import families, market, sim

PROTOCOL_PATH = Path(__file__).with_name("protocol.json")


def load_protocol(path: Path | None = None) -> dict:
    return json.loads(Path(path or PROTOCOL_PATH).read_text(encoding="utf-8"))


def rule_hash(rule: dict) -> str:
    return hashlib.sha1(json.dumps(rule, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


def run_rule(rule: dict, sessions: list[dict], costs: dict | None = None):
    """回傳 (交易, 有測的場次 key, 被排除的 [(key, 原因)], 各場「開盤到平倉」的漲跌點數)。"""
    trades, days, skipped, moves = [], [], [], []
    for s in sessions:
        if rule["session"] != "both" and s["session"] != rule["session"]:
            continue
        if s["quality"]:
            skipped.append((s["key"], s["quality"]))
            continue
        days.append(s["key"])
        trades += sim.simulate(s, rule, costs)
        moves.append(session_move(s, rule["exits"]["flat_at"]))
    return trades, days, skipped, moves


def session_move(s: dict, flat_at: str | None) -> float:
    kind = s["session"]
    flat = market.clock_to_sec(flat_at or market.DEFAULT_FLAT[kind], kind)
    end = next((p for t, p in zip(s["t"], s["p"]) if t >= flat), s["p"][-1])
    return end - s["p"][0]


def _pf(nets: list[float]):
    win, loss = sum(x for x in nets if x > 0), -sum(x for x in nets if x < 0)
    if loss > 0:
        return win / loss
    return None            # 沒有虧損單（或沒有交易）：報告顯示「無虧損單」


def _mdd(nets: list[float]) -> float:
    peak = cum = worst = 0.0
    for x in nets:
        cum += x
        peak = max(peak, cum)
        worst = min(worst, cum - peak)
    return worst


def summarize(trades: list[dict]) -> dict:
    nets = [t["ntd"] for t in trades]
    n = len(nets)
    return {"n_trades": n, "net_ntd": sum(nets), "gross_pts": sum(t["pts"] for t in trades),
            "cost_ntd": sum(t["cost"] for t in trades), "win_rate": (sum(1 for x in nets if x > 0) / n) if n else None,
            "avg_ntd": (sum(nets) / n) if n else None, "pf": _pf(nets), "mdd_ntd": _mdd(nets),
            "best_ntd": max(nets) if n else None, "worst_ntd": min(nets) if n else None}


def daily_nets(trades: list[dict], days: list[str]) -> list[float]:
    by = {k: 0.0 for k in days}
    for t in trades:
        by[t["key"]] = by.get(t["key"], 0.0) + t["ntd"]
    return [by[k] for k in days]


def bootstrap_ci(xs: list[float], iters: int, level: float, seed: int) -> tuple[float, float, float | None]:
    """每天損益的平均：重抽樣信賴區間與 t 值。"""
    n = len(xs)
    if n < 2:
        return 0.0, 0.0, None
    rng = random.Random(seed)
    means = sorted(sum(xs[rng.randrange(n)] for _ in range(n)) / n for _ in range(iters))
    lo = means[int((1 - level) / 2 * iters)]
    hi = means[min(iters - 1, int((1 + level) / 2 * iters))]
    mu = sum(xs) / n
    sd = math.sqrt(sum((x - mu) ** 2 for x in xs) / (n - 1))
    return lo, hi, (mu / (sd / math.sqrt(n)) if sd > 0 else None)


def neighbor_rules(rule: dict) -> list[tuple[tuple, dict]]:
    """每個數字參數各調成 0.5 倍與 2 倍（0＝關閉的參數不動）；回傳 [((區, 名, 新值), 規則)]。"""
    out = []
    fam = rule["family"]
    for section, spec in (("params", families.FAMILIES[fam]["params"]), ("exits", families.EXIT_SPEC)):
        for k, sp in spec.items():
            if sp["type"] not in ("int", "float") or k == "max_entries":
                continue
            v = rule[section][k]
            if not v:
                continue
            for f in (0.5, 2.0):
                nv = v * f
                if sp["type"] == "int":
                    nv = int(round(nv))
                    if nv == v:
                        nv = v + (1 if f > 1 else -1)
                nv = min(max(nv, sp["min"]), sp["max"])
                if nv == v:
                    continue
                r2 = copy.deepcopy(rule)
                r2[section][k] = nv
                n2, errs = families.normalize_rule(r2)
                if not errs:
                    out.append(((section, k, nv), n2))
    return out


def evaluate(rule: dict, sessions: list[dict], protocol: dict, costs: dict | None = None,
             frozen_at: str | None = None, extras: bool = True) -> dict:
    costs = dict(sim.DEFAULT_COSTS, **(costs or {}))
    trades, days, skipped, moves = run_rule(rule, sessions, costs)
    res = {"rule": rule, "rule_hash": rule_hash(rule), "costs": costs, "n_days": len(days), "skipped": skipped,
           "first_day": days[0] if days else None, "last_day": days[-1] if days else None}
    res.update(summarize(trades))
    res["trades"] = trades
    dn = daily_nets(trades, days)
    lo, hi, tstat = bootstrap_ci(dn, int(protocol["boot_iters"]), protocol["ci_level"], protocol["seed"])
    res.update(daily_mean=(sum(dn) / len(dn)) if dn else 0.0, ci_low=lo, ci_high=hi, t_stat=tstat)
    k = int(round(len(days) * protocol["split_frac"]))
    first, second = set(days[:k]), set(days[k:])
    res["first_part"] = dict(summarize([t for t in trades if t["key"] in first]), days=len(first))
    res["second_part"] = dict(summarize([t for t in trades if t["key"] in second]), days=len(second))
    longs, shorts = [t for t in trades if t["dir"] > 0], [t for t in trades if t["dir"] < 0]
    res["long"], res["short"] = summarize(longs), summarize(shorts)
    if frozen_at:
        fdays = {s["key"] for s in sessions if s["key"] in set(days) and s["date"] > frozen_at}
        res["forward"] = dict(summarize([t for t in trades if t["key"] in fdays]), days=len(fdays), frozen_at=frozen_at)
    res["market_move_pts"] = sum(moves)
    if trades:
        def hold(sign):
            return sum(sign * (t["raw_out"] - t["raw_in"]) * costs["mult"] - t["cost"] - 2 * costs["slip_pts"] * costs["mult"] for t in trades)
        res["hold_long_ntd"], res["hold_short_ntd"] = hold(1), hold(-1)
    else:
        res["hold_long_ntd"] = res["hold_short_ntd"] = 0.0
    # 控制組：同樣的進出時間，全部改成單一方向（取較好的那個方向）。贏不過它，就只是在賺市場漂移。
    res["same_dir_hold_ntd"] = max(res["hold_long_ntd"], res["hold_short_ntd"])
    res["best_hold_dir"] = 1 if res["hold_long_ntd"] >= res["hold_short_ntd"] else -1
    if extras and trades:
        stress = dict(costs, slip_pts=costs["slip_pts"] + protocol["stress_extra_slip_pts"])
        st_trades = run_rule(rule, sessions, stress)[0]
        res["stress_net_ntd"], res["stress_slip_pts"] = sum(t["ntd"] for t in st_trades), stress["slip_pts"]
        nb = []
        for (sec, name, val), r2 in neighbor_rules(rule):
            tr2 = run_rule(r2, sessions, costs)[0]
            nb.append({"param": f"{sec}.{name}", "value": val, "n_trades": len(tr2), "net_ntd": sum(t["ntd"] for t in tr2)})
        res["neighbors"] = nb
        res["neighbor_positive_share"] = (sum(1 for x in nb if x["net_ntd"] > 0) / len(nb)) if nb else None
    return res


def judge(res: dict, protocol: dict) -> tuple[str, list[str]]:
    """回傳 (等級, 原因清單)。原因一律寫白話，報告直接引用。"""
    n, net = res["n_trades"], res["net_ntd"]
    if n == 0:
        return "inconclusive", ["規則在這段資料裡沒有觸發任何交易"]
    if n < protocol["min_trades"] or res["n_days"] < protocol["min_days"]:
        sign = "目前是賺的" if net > 0 else "目前是賠的"
        return "inconclusive", [f"交易只有 {n} 筆（門檻 {protocol['min_trades']}）、涵蓋 {res['n_days']} 場（門檻 {protocol['min_days']}）——樣本太少，{sign}也不能下結論"]
    pf = res["pf"]
    if net <= 0 or (pf is not None and pf < 1.0):
        return "reject", [f"扣成本後淨損益 {net:,.0f} 元（PF {'無虧損單' if pf is None else f'{pf:.2f}'}）"]
    fails = []
    if pf is not None and pf < protocol["min_pf"]:
        fails.append(f"PF {pf:.2f} 低於門檻 {protocol['min_pf']}")
    if res["ci_low"] <= 0:
        fails.append(f"每日平均損益的 {int(protocol['ci_level'] * 100)}% 區間下限 {res['ci_low']:,.0f} 元 ≤ 0（賺的可能只是運氣）")
    for name, part in (("前段", res["first_part"]), ("後段", res["second_part"])):
        if part["net_ntd"] <= 0:
            fails.append(f"{name}（{part['days']} 場）淨損益 {part['net_ntd']:,.0f} 元 ≤ 0，賺錢沒有貫穿整段")
    if "stress_net_ntd" in res and res["stress_net_ntd"] <= 0:
        fails.append(f"滑價拉到每次 {res['stress_slip_pts']:g} 點後淨損益變成 {res['stress_net_ntd']:,.0f} 元（吃不起成本）")
    share = res.get("neighbor_positive_share")
    if share is not None and share < protocol["min_neighbor_positive_share"]:
        fails.append(f"參數調成 0.5 倍／2 倍後只有 {share * 100:.0f}% 還賺錢（對參數太敏感）")
    if net <= res["same_dir_hold_ntd"]:
        d = "做多" if res["best_hold_dir"] > 0 else "做空"
        fails.append(f"同樣的進出時間全部改成單向{d}可賺 {res['same_dir_hold_ntd']:,.0f} 元，不輸這個策略——可能只是靠市場漂移")
    if fails:
        return "watch", fails
    fw = res.get("forward") or {"days": 0, "net_ntd": 0.0, "frozen_at": "（未設凍結日）"}
    need = protocol["min_forward_days"]
    if fw["days"] >= need:
        if fw["net_ntd"] > 0:
            return "candidate", [f"回測的檢查全過，且凍結日 {fw['frozen_at']} 之後 {fw['days']} 場前瞻淨損益 {fw['net_ntd']:+,.0f} 元；仍要在回測台交叉驗證，上線必須使用者說「合併」"]
        return "watch", [f"回測的檢查全過，但凍結日 {fw['frozen_at']} 之後 {fw['days']} 場前瞻淨損益 {fw['net_ntd']:,.0f} 元 ≤ 0——回測的優勢沒有延續"]
    return "pending_forward", [f"回測的檢查全部通過，但凍結日 {fw['frozen_at']} 之後只有 {fw['days']} 場前瞻資料（需要 {need} 場）；等新資料進來再判定，在那之前不是候選"]


TIER_ZH = {"reject": "淘汰", "inconclusive": "樣本不足", "watch": "觀察", "pending_forward": "待前瞻", "candidate": "候選"}


def update_tested_log(path: Path, entries: list[tuple[str, str]], data_range: str, today: str) -> int:
    """累計「到底試過幾組不同規則」：試越多組，越容易有一組剛好賺錢，報告要把這個數字攤出來。"""
    p = Path(path)
    log = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"rules": {}}
    for rid, h in entries:
        if h not in log["rules"]:
            log["rules"][h] = {"first_card": rid, "first_tested": today, "data_range": data_range}
    p.write_text(json.dumps(log, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return len(log["rules"])
