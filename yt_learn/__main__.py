"""命令列：python -m yt_learn <指令>。

fetch      抓逐字稿（要連 YouTube：在 Actions 或你的電腦跑）
import     手動匯入貼上的逐字稿／字幕檔
mine       逐字稿探勘（關鍵字統計、參數線索）
data       sync＝把台海期權資料分支的行情抽到 yt_learn/.cache；info＝看資料範圍與品質
validate   檢查 cards/ 與 baseline/ 的策略卡格式
backtest   回測策略卡，寫報告到 reports/
status     目前有幾支逐字稿、幾張卡、最近抓取結果
families   列出可用的策略族與參數
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from . import __version__, backtest as bt, cards as cards_mod, families, fetch as fetch_mod, importer, market, mine, report, sim
from .sources import canonical_url, parse_lines, read_sources

PKG = Path(__file__).resolve().parent
DATA, CARDS, BASELINE, REPORTS = PKG / "data", PKG / "cards", PKG / "baseline", PKG / "reports"
TRANS, MINED = DATA / "transcripts", DATA / "mined"


def cmd_fetch(a) -> int:
    srcs = read_sources(PKG / "sources.txt")
    if a.extra:
        have = {s["id"] for s in srcs}
        srcs += [s for s in parse_lines(a.extra.replace(",", " ").splitlines()) if s["id"] not in have]
    if a.only:
        srcs = [s for s in srcs if s["id"] == a.only]
    if not srcs:
        print("sources.txt 沒有任何影片（一行一個連結或 11 碼 ID）")
        return 0
    cookies = a.cookies or os.environ.get("YT_COOKIES_FILE") or None
    results = []
    for s in srcs:
        if not a.force and fetch_mod.has_transcript(TRANS, s["id"]):
            results.append({"id": s["id"], "status": "skipped", "message": "已經有逐字稿"})
            continue
        r = fetch_mod.fetch_one(s["id"], TRANS, cookies=cookies)
        results.append(r)
        print(f"{r['status']:<11} {s['id']}  {r['message'][:120]}")
    fetch_mod.append_log(TRANS, [r for r in results if r["status"] != "skipped"])
    n_ok = sum(1 for r in results if r["status"] in ("ok", "skipped"))
    print(f"完成：{n_ok}／{len(results)} 支有逐字稿（skipped＝本來就有）")
    wanted = [r for r in results if r["status"] not in ("ok", "skipped")]
    if wanted and not any(r["status"] in ("ok", "skipped") for r in results):
        print("全部抓不到：YouTube 可能擋了這台機器的 IP。改用 yt_learn/run_on_pc.bat（你的電腦），或把逐字稿貼成檔案用 import 指令匯入。")
        return 3
    return 0


def cmd_import(a) -> int:
    r = importer.import_file(Path(a.file), TRANS, url=a.url or "", title=a.title or "", channel=a.channel or "", lang=a.lang)
    print(f"已匯入 {r['id']}：{r['segments']} 段、{r['chars']} 字")
    return 0


def cmd_mine(a) -> int:
    done = mine.mine_all(TRANS, MINED, only=a.id)
    print(f"探勘完成：{len(done)} 支（{', '.join(done[:5])}{'…' if len(done) > 5 else ''}）")
    return 0


def cmd_data(a) -> int:
    if a.action == "sync":
        info = market.sync_data(branch=a.branch)
        print(f"已同步 {info['branch']} @ {info['sha'][:10]} → yt_learn/.cache/data")
    root = market.find_data_root(a.data)
    if root is None:
        print("找不到行情資料；先跑 python -m yt_learn data sync")
        return 2
    ss = market.load_sessions(root)
    for kind, name in (("day", "日盤"), ("night", "夜盤")):
        xs = [s for s in ss if s["session"] == kind]
        ok = [s for s in xs if not s["quality"]]
        print(f"{name}：{len(xs)} 場（可用 {len(ok)}）{xs[0]['key']}～{xs[-1]['key']}" if xs else f"{name}：沒有資料")
    for s in ss:
        if s["quality"]:
            print(f"  排除 {s['key']}：{s['quality']}")
    return 0


def _all_cards(which: str):
    dirs = {"cards": [CARDS], "baseline": [BASELINE], "all": [CARDS, BASELINE]}[which]
    return cards_mod.load_cards(*dirs)


def cmd_validate(a) -> int:
    bad = 0
    for path, card in _all_cards("all"):
        errs = cards_mod.validate_card(card)
        if errs:
            bad += 1
            print(f"✗ {path.name}")
            for e in errs:
                print(f"    {e}")
    n = len(_all_cards("all"))
    print(f"檢查 {n} 張卡：{'全部通過' if not bad else f'{bad} 張有問題'}")
    return 1 if bad else 0


def cmd_backtest(a) -> int:
    root = market.find_data_root(a.data)
    if root is None:
        print("找不到行情資料：先跑 python -m yt_learn data sync（或用 --data 指到有 history/ticks 的資料夾）")
        return 2
    loaded = _all_cards(a.set)
    errs = [(p.name, cards_mod.validate_card(c)) for p, c in loaded]
    errs = [(n, e) for n, e in errs if e]
    if errs:
        for n, e in errs:
            print(f"✗ {n}: {'；'.join(e)}")
        return 1
    sessions = market.load_sessions(root)
    proto = bt.load_protocol()
    items, untestable = [], []
    for path, card in loaded:
        if not card["testable"]:
            untestable.append(card)
            continue
        rule = cards_mod.card_rule(card)
        res = bt.evaluate(rule, sessions, proto, frozen_at=card.get("frozen_at"))
        tier, why = bt.judge(res, proto)
        items.append({"id": card["id"], "card": card, "result": res, "tier": tier, "reasons": why})
        print(f"{card['id']:<34} 交易 {res['n_trades']:>3}／{res['n_days']:>2} 場  淨 {res['net_ntd']:>+10,.0f}  {bt.TIER_ZH[tier]}")
    today = a.today or datetime.now(market.TZ8).strftime("%Y-%m-%d")
    day_s = [s for s in sessions if s["session"] == "day"]
    night_s = [s for s in sessions if s["session"] == "night"]
    src = {}
    sp = root / "SOURCE.json"
    if sp.exists():
        src = json.loads(sp.read_text(encoding="utf-8"))
    skipped = [(s["key"], s["quality"]) for s in sessions if s["quality"]]
    REPORTS.mkdir(parents=True, exist_ok=True)
    log_path = REPORTS / "tested_log.json"
    if a.no_log:
        k = len(json.loads(log_path.read_text(encoding="utf-8"))["rules"]) if log_path.exists() else 0
    else:
        k = bt.update_tested_log(log_path, [(it["id"], it["result"]["rule_hash"]) for it in items],
                                 f"{sessions[0]['date']}～{sessions[-1]['date']}", today)
    meta = {"today": today, "version": __version__, "branch": src.get("branch", "?"), "sha": src.get("sha", "?"),
            "n_day": len(day_s), "n_night": len(night_s), "range": f"{sessions[0]['date']}～{sessions[-1]['date']}",
            "cost": {"mult": sim.DEFAULT_COSTS["mult"], "fee": sim.DEFAULT_COSTS["fee_per_side"],
                     "slip": sim.DEFAULT_COSTS["slip_pts"], "sslip": sim.DEFAULT_COSTS["stop_slip_pts"]},
            "proto": proto, "k_rules": k, "skipped": skipped}
    title = {"cards": "影片策略卡回測報告", "baseline": "基準線回測報告（教科書預設參數，非影片來源）", "all": "策略卡與基準線回測報告"}[a.set]
    md = report.render_markdown(title, items, meta)
    if untestable:
        md += "\n## 不可回測的卡（只存知識，沒有回測過）\n\n" + "\n".join(f"- {c['id']}：{c['title']}——{c['why_not_testable']}" for c in untestable) + "\n"
    (REPORTS / f"{a.set}.md").write_text(md, encoding="utf-8")
    (REPORTS / f"{a.set}.json").write_text(report.to_json(items, meta), encoding="utf-8")
    print(f"報告：yt_learn/reports/{a.set}.md、{a.set}.json（累計試過 {k} 組不同規則）")
    return 0


def cmd_status(a) -> int:
    n_tr = len(list(TRANS.glob("*.json"))) if TRANS.exists() else 0
    n_mined = len(list(MINED.glob("*.json"))) if MINED.exists() else 0
    srcs = read_sources(PKG / "sources.txt")
    print(f"影片清單 {len(srcs)} 支；逐字稿 {n_tr} 支；已探勘 {n_mined} 支")
    missing = [s["id"] for s in srcs if not fetch_mod.has_transcript(TRANS, s["id"])]
    if missing:
        print("  還沒有逐字稿：" + "、".join(missing))
    cs = cards_mod.load_cards(CARDS) if CARDS.exists() else []
    by = {}
    for _, c in cs:
        by[c.get("status", "?")] = by.get(c.get("status", "?"), 0) + 1
    print(f"策略卡 {len(cs)} 張：" + ("、".join(f"{k} {v}" for k, v in sorted(by.items())) or "（還沒有）"))
    log = DATA / "fetch_log.json"
    if log.exists():
        for r in json.loads(log.read_text(encoding="utf-8"))[-5:]:
            print(f"  抓取紀錄 {r['at']} {r['status']:<11} {r['id']} {r['message'][:60]}")
    root = market.find_data_root(None)
    print("行情資料：" + (str(root) if root else "尚未同步（python -m yt_learn data sync）"))
    return 0


def cmd_families(a) -> int:
    for name, f in families.FAMILIES.items():
        print(f"{name}：{f['doc']}")
        for k, sp in f["params"].items():
            rng = f"{sp['min']}～{sp['max']}" if "min" in sp else (sp.get("choices") or "")
            print(f"    {k} = {sp['default']}  {rng}")
    print("出場與時間（exits，所有家族共用）：")
    for k, sp in families.EXIT_SPEC.items():
        rng = f"{sp['min']}～{sp['max']}" if "min" in sp else ""
        print(f"    {k} = {sp['default']}  {rng}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m yt_learn", description="YouTube 影片資料學習專案（給台海期權用）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("fetch", help="抓逐字稿（要連 YouTube）")
    p.add_argument("--extra", default="", help="額外的連結或 ID（空白分隔）")
    p.add_argument("--only", default="", help="只抓這個影片 ID")
    p.add_argument("--force", action="store_true", help="已經有逐字稿也重抓")
    p.add_argument("--cookies", default="", help="yt-dlp 的 cookies.txt 路徑（選用）")
    p.set_defaults(fn=cmd_fetch)
    p = sub.add_parser("import", help="手動匯入逐字稿檔（txt／srt／vtt／json3）")
    p.add_argument("file")
    p.add_argument("--url", default="")
    p.add_argument("--title", default="")
    p.add_argument("--channel", default="")
    p.add_argument("--lang", default="zh-TW")
    p.set_defaults(fn=cmd_import)
    p = sub.add_parser("mine", help="逐字稿探勘")
    p.add_argument("--id", default=None)
    p.set_defaults(fn=cmd_mine)
    p = sub.add_parser("data", help="行情資料同步與檢查")
    p.add_argument("action", choices=["sync", "info"])
    p.add_argument("--branch", default=market.DATA_BRANCH)
    p.add_argument("--data", default=None)
    p.set_defaults(fn=cmd_data)
    p = sub.add_parser("validate", help="檢查策略卡格式")
    p.set_defaults(fn=cmd_validate)
    p = sub.add_parser("backtest", help="回測策略卡")
    p.add_argument("--set", choices=["cards", "baseline", "all"], default="cards")
    p.add_argument("--data", default=None, help="行情資料根目錄（內含 history/ticks）")
    p.add_argument("--today", default=None)
    p.add_argument("--no-log", action="store_true", help="不更新累計試過幾組規則的紀錄")
    p.set_defaults(fn=cmd_backtest)
    p = sub.add_parser("status", help="目前進度")
    p.set_defaults(fn=cmd_status)
    p = sub.add_parser("families", help="列出策略族")
    p.set_defaults(fn=cmd_families)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
