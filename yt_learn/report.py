"""報告：把評估結果寫成繁體中文 Markdown（給人看）與 JSON（給程式看）。"""
from __future__ import annotations

import json
from pathlib import Path

from . import backtest as bt
from . import market

COST_LINE = "微台每點 {mult} 元；手續費每口單邊 {fee:g} 元；期交稅十萬分之二；滑價每次成交 {slip:g} 點（停損／移動停利再多 {sslip:g} 點）；固定 1 口。"


def money(x) -> str:
    return "—" if x is None else f"{x:+,.0f}"


def pf_txt(x) -> str:
    return "無虧損單" if x is None else f"{x:.2f}"


def pct_txt(x) -> str:
    return "—" if x is None else f"{x * 100:.0f}%"


def num_txt(x) -> str:
    return "—" if x is None else f"{x:.2f}"


def fwd_txt(r: dict) -> str:
    f = r.get("forward")
    return "—" if not f else (f"{f['days']} 場" if f["days"] == 0 else f"{f['days']} 場 {money(f['net_ntd'])}")


def rule_line(r: dict) -> str:
    p = "，".join(f"{k}={v}" for k, v in r["params"].items())
    ex = "，".join(f"{k}={v}" for k, v in r["exits"].items() if v not in (None, 0, 0.0, True) or k in ("bar_min",))
    return f"{r['family']}（{p}）；{r['session']}；出場／時間：{ex}"


def trade_line(t: dict) -> str:
    d = "多" if t["dir"] > 0 else "空"
    return f"{t['key']} {d} {market.sec_to_clock(t['t_in'])}→{market.sec_to_clock(t['t_out'])} {t['px_in']:.0f}→{t['px_out']:.0f}（{t['pts']:+.0f} 點，{t['ntd']:+,.0f} 元，{t['reason']}）"


def render_markdown(title: str, items: list[dict], meta: dict) -> str:
    L = [f"# {title}", ""]
    L += [f"- 產生時間：{meta['today']}（程式版本 {meta.get('version', '?')}）",
          f"- 行情資料：台海期權資料分支 `{meta.get('branch', '?')}`，commit `{str(meta.get('sha', '?'))[:10]}`；日盤 {meta['n_day']} 場、夜盤 {meta['n_night']} 場（{meta['range']}）",
          f"- 成本與成交假設：{COST_LINE.format(**meta['cost'])} 訊號在 K 棒收完才決定、下一根開盤成交；同一根同時碰到停損與停利算停損先。",
          f"- 判定門檻（protocol.json，事先寫死）：交易 ≥ {meta['proto']['min_trades']} 筆且 ≥ {meta['proto']['min_days']} 場；PF ≥ {meta['proto']['min_pf']}；"
          f"每日平均損益 {int(meta['proto']['ci_level'] * 100)}% 區間下限 > 0；前段／後段都賺；滑價再加 {meta['proto']['stress_extra_slip_pts']:g} 點仍賺；參數 0.5 倍／2 倍至少 {int(meta['proto']['min_neighbor_positive_share'] * 100)}% 仍賺；贏過「同進出時間單向持有（較好的方向）」；"
          f"最後一關是凍結日之後至少 {meta['proto']['min_forward_days']} 場的前瞻淨損益為正——只靠過去資料最高只能到「待前瞻」。",
          f"- 運氣的底線：這批 {len(items)} 組就算全是隨機，光是「每日平均區間下限 > 0」這一關，預期也會有約 {len(items) * (1 - meta['proto']['ci_level']) / 2:.1f} 組過關。",
          f"- 累計試過的不同規則：**{meta['k_rules']} 組**（試越多組，越容易有一組只是剛好賺錢）。", ""]
    if meta.get("skipped"):
        L += ["- 排除的場次：" + "；".join(f"{k}（{why}）" for k, why in meta["skipped"]), ""]
    L += ["## 總表", "", "| 卡片 | 場次 | 交易 | 淨損益(元) | PF | 前段／後段(元) | 每日平均區間(元) | 單向持有(元) | 前瞻 | 判定 |", "|---|---|---|---|---|---|---|---|---|---|"]
    for it in items:
        r = it["result"]
        L.append(f"| {it['id']} | {r['n_days']} | {r['n_trades']} | {money(r['net_ntd'])} | {pf_txt(r['pf'])} | "
                 f"{money(r['first_part']['net_ntd'])}／{money(r['second_part']['net_ntd'])} | {money(r['ci_low'])}～{money(r['ci_high'])} | "
                 f"{money(r['same_dir_hold_ntd'])} | {fwd_txt(r)} | **{bt.TIER_ZH[it['tier']]}** |")
    L.append("")
    for it in items:
        r, c = it["result"], it["card"]
        L += [f"## {it['id']}：{c['title']}", ""]
        if c.get("origin") == "video":
            v = c.get("video", {})
            L.append(f"- 影片說法：{c['claim']}（影片 `{v.get('id')}`{('《' + v['title'] + '》') if v.get('title') else ''}）")
            for q in c.get("quotes", [])[:3]:
                ts = "" if q.get("t") is None else f"[{int(q['t']) // 60:02d}:{int(q['t']) % 60:02d}] "
                L.append(f"  - 原句 {ts}「{q['text']}」")
            if c.get("claimed_edge"):
                L.append(f"- 影片宣稱的績效（**未驗證**）：{c['claimed_edge']}")
            L.append(f"- 說法怎麼翻成參數：{c.get('translation_notes', '')}")
        else:
            L.append(f"- 基準線（教科書預設參數，不是影片來源）：{c['claim']}")
        L += [f"- 規則：{rule_line(r['rule'])}",
              f"- 成績：{r['n_trades']} 筆交易／{r['n_days']} 場；淨損益 {money(r['net_ntd'])} 元（毛 {r['gross_pts']:+,.0f} 點、成本 {r['cost_ntd']:,.0f} 元）；"
              f"勝率 {pct_txt(r['win_rate'])}；PF {pf_txt(r['pf'])}；最大回落 {money(r['mdd_ntd'])} 元；平均每筆 {money(r['avg_ntd'])} 元",
              f"- 多／空：做多 {r['long']['n_trades']} 筆 {money(r['long']['net_ntd'])} 元；做空 {r['short']['n_trades']} 筆 {money(r['short']['net_ntd'])} 元",
              f"- 分段：前 {r['first_part']['days']} 場 {money(r['first_part']['net_ntd'])} 元（{r['first_part']['n_trades']} 筆）；後 {r['second_part']['days']} 場 {money(r['second_part']['net_ntd'])} 元（{r['second_part']['n_trades']} 筆）"]
        if r.get("forward"):
            f = r["forward"]
            L.append(f"- 前瞻（凍結日 {f['frozen_at']} 之後）：{f['days']} 場、{f['n_trades']} 筆、{money(f['net_ntd'])} 元" + ("（還沒有新資料）" if f["days"] == 0 else ""))
        L.append(f"- 每日平均 {money(r['daily_mean'])} 元，{int(meta['proto']['ci_level'] * 100)}% 區間 {money(r['ci_low'])}～{money(r['ci_high'])}；t 值 {num_txt(r['t_stat'])}")
        L.append(f"- 市場漂移檢查：這段期間每場「開盤→平倉」累計 {r['market_move_pts']:+,.0f} 點；同樣進出時間全部做多 {money(r['hold_long_ntd'])} 元、全部做空 {money(r['hold_short_ntd'])} 元（較好的是單向{'做多' if r['best_hold_dir'] > 0 else '做空'}）")
        if "stress_net_ntd" in r:
            L.append(f"- 成本壓力：滑價每次 {r['stress_slip_pts']:g} 點時淨損益 {money(r['stress_net_ntd'])} 元")
        if r.get("neighbors"):
            sh = r.get("neighbor_positive_share") or 0
            L.append(f"- 鄰近參數（0.5 倍／2 倍）：{sum(1 for x in r['neighbors'] if x['net_ntd'] > 0)}／{len(r['neighbors'])} 組仍賺（{sh * 100:.0f}%）："
                     + "；".join(f"{x['param']}={x['value']:g}→{money(x['net_ntd'])}" for x in r["neighbors"]))
        L += [f"- **判定：{bt.TIER_ZH[it['tier']]}**"] + [f"  - {w}" for w in it["reasons"]]
        if r["trades"]:
            L.append("- 前 5 筆交易（拿來人工抽查，不是挑好看的）：")
            L += [f"  - {trade_line(t)}" for t in r["trades"][:5]]
        L.append("")
    L += ["## 讀報告前先知道", "",
          "- 樣本只有幾十個交易日、一段單邊起伏很大的行情（指數約 45,500 → 35,900 → 38,700）；就算全部通過，也只是「候選」，不是證明有優勢。",
          "- 同一批資料試的規則越多，越容易有一組只是運氣好（見上方累計組數）；所以每張卡的參數必須在看結果前就定好（frozen_at），之後新進的資料才是真正的前瞻驗證。",
          "- 做空為主的策略在這段下跌期間容易賺錢——看「市場漂移檢查」那一行，若同樣進出時間單向持有賺得更多，就是在賺漂移。",
          "- 資料是 20 秒取樣、沒有成交量、沒有選擇權報價；取樣之間的極值只靠交易所的當日高低跳動補回，停損判斷仍偏樂觀。",
          "- 影片的點數（停損 30 點…）是在別的指數水位講的，這裡波動大很多；請看卡片的 translation_notes 怎麼換算。",
          "- 通過回測不等於可以上線：要上線必須使用者明確說「合併」，並先在台海期權的回測台用同一套資料交叉驗證。", ""]
    return "\n".join(L)


def to_json(items: list[dict], meta: dict) -> str:
    def clean(r):
        r = dict(r)
        r["trades"] = [{k: (round(v, 2) if isinstance(v, float) else v) for k, v in t.items()} for t in r["trades"]]
        return r
    out = {"meta": meta, "cards": [{"id": it["id"], "title": it["card"]["title"], "origin": it["card"].get("origin"),
                                    "tier": it["tier"], "reasons": it["reasons"], "result": clean(it["result"])} for it in items]}
    return json.dumps(out, ensure_ascii=False, indent=1, default=str) + "\n"
