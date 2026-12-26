import json
import random

from yt_learn import __main__ as cli
from yt_learn import cards as cardmod


def make_root(tmp_path, n_days=24, seed=3):
    """造一個假的資料根目錄：n_days 個日盤（每分鐘一筆、隨機漫步）＋ closes。"""
    rng = random.Random(seed)
    d = tmp_path / "history" / "ticks"
    d.mkdir(parents=True)
    px, closes = 40000.0, [40000.0] * 10
    for i in range(n_days):
        date = f"2026-03-{i + 1:02d}"
        t = [31519 + 20 * k for k in range(900)]
        p, h, l = [], [], []
        px += rng.uniform(-150, 150)
        hi = lo = px
        for _ in t:
            px += rng.uniform(-12, 12)
            p.append(round(px)), 
            hi, lo = max(hi, px), min(lo, px)
            h.append(round(hi)), l.append(round(lo))
        closes = closes[1:] + [p[-1]]
        json.dump({"date": date, "t": t, "p": p, "h": h, "l": l, "closes": closes[:-1]}, open(d / f"{date}.json", "w"))
    return tmp_path


def test_validate_and_families_and_status(capsys, tmp_path, monkeypatch):
    assert cli.main(["validate"]) == 0
    assert cli.main(["families"]) == 0
    out = capsys.readouterr().out
    assert "orb：" in out and "stop_pct" in out and "全部通過" in out
    monkeypatch.setattr(cli, "DATA", tmp_path / "data")
    monkeypatch.setattr(cli, "TRANS", tmp_path / "data" / "transcripts")
    monkeypatch.setattr(cli, "MINED", tmp_path / "data" / "mined")
    assert cli.main(["status"]) == 0


def test_import_mine_roundtrip(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "TRANS", tmp_path / "t")
    monkeypatch.setattr(cli, "MINED", tmp_path / "m")
    f = tmp_path / "x.txt"
    f.write_text("0:00\n今天講開盤區間突破\n0:10\n停損設三十點，夜盤不做\n", encoding="utf-8")
    assert cli.main(["import", str(f), "--url", "https://youtu.be/7RZ9Ctot5No", "--title", "測試"]) == 0
    assert cli.main(["mine"]) == 0
    res = json.loads((tmp_path / "m" / "7RZ9Ctot5No.json").read_text(encoding="utf-8"))
    assert res["terms"]["進出場"]["突破"] == 1 and any(h["kw"] == "停損" and h["num"] == 30 for h in res["hints"])


def test_backtest_cli_writes_reports(tmp_path, monkeypatch, capsys):
    root = make_root(tmp_path / "data_root")
    reports = tmp_path / "reports"
    monkeypatch.setattr(cli, "REPORTS", reports)
    assert cli.main(["backtest", "--set", "baseline", "--data", str(root), "--today", "2026-12-26"]) == 0
    md = (reports / "baseline.md").read_text(encoding="utf-8")
    assert "## 總表" in md and "b03-orb15-breakout-day" in md and "讀報告前先知道" in md
    data = json.loads((reports / "baseline.json").read_text(encoding="utf-8"))
    assert len(data["cards"]) >= 10 and {c["tier"] for c in data["cards"]} <= {"reject", "inconclusive", "watch", "pending_forward", "candidate"}
    log = json.loads((reports / "tested_log.json").read_text(encoding="utf-8"))
    assert len(log["rules"]) == len(data["cards"])
    # 沒資料根目錄 → 明確的錯誤碼
    monkeypatch.setattr(cli.market, "find_data_root", lambda x: None)
    assert cli.main(["backtest", "--set", "baseline"]) == 2
