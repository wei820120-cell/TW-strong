#!/usr/bin/env python3
"""build_data.fill_volume／load_volfill 與 refresh.kick_volume_fill 的單元測試（不連網、不碰 GitHub）。
pytest 或直接 python3 都能跑：python3 dashboard/dev/test_volume_fill.py"""
import json
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build_data as bd  # noqa: E402
import refresh as rf  # noqa: E402


# ───────────── build_data：補數字 ─────────────
def test_fill_only_fills_missing_and_never_overrides_report():
    rows = [{"c": "2330"}, {"c": "6908", "vol": 111, "amt": 1.1}, {"c": "1101"}, {"c": "2002", "vol": 5}]
    vf = {"2026-12-30": {"2330": [3000, 30.39], "6908": [7700, 10.32], "2002": [9, 0.5]}}
    n = bd.fill_volume(rows, "2026-12-30", vf)
    assert rows[0] == {"c": "2330", "vol": 3000, "amt": 30.39}                   # 空的：補
    assert rows[1] == {"c": "6908", "vol": 111, "amt": 1.1}                      # 報告自己有：不動
    assert rows[2] == {"c": "1101"}                                              # 抓的檔裡沒有：維持空白，不估
    assert rows[3] == {"c": "2002", "vol": 5, "amt": 0.5}                        # 各自只補空的
    assert n == 3                                                                # 有成交量的檔數：2330、6908、2002


def test_fill_needs_same_date_and_handles_bad_values():
    rows = [{"c": "2330"}]
    assert bd.fill_volume(rows, "2026-12-29", {"2026-12-30": {"2330": [1, 1.0]}}) == 0 and rows == [{"c": "2330"}]   # 日期不同不補
    rows = [{"c": "2330"}, {"c": "2317"}, {"c": "2454"}]
    vf = {"d": {"2330": [None, 5.0], "2317": "oops", "2454": [10]}}
    assert bd.fill_volume(rows, "d", vf) == 0
    assert rows[0] == {"c": "2330", "amt": 5.0}                                   # 張數是 None、金額有：只補金額
    assert rows[1] == {"c": "2317"} and rows[2] == {"c": "2454"}                  # 格式怪的略過
    assert bd.fill_volume([], "d", vf) == 0
    assert bd.fill_volume([{"c": "x"}], "d", {}) == 0


def test_load_volfill_reads_dated_files_only_and_skips_broken():
    with tempfile.TemporaryDirectory() as td:
        sub = Path(td) / "dashboard" / "volume"
        sub.mkdir(parents=True)
        (sub / "2026-12-30.json").write_text(json.dumps({"date": "2026-12-30", "rows": {"2330": [1, 2.0]}}), encoding="utf-8")
        (sub / "2026-12-29.json").write_text(json.dumps({"rows": {"2317": [3, 4.0]}}), encoding="utf-8")      # 沒有 date 欄：用檔名
        (sub / "2026-12-28.json").write_text("{ broken", encoding="utf-8")
        (sub / "2026-12-27.json").write_text(json.dumps({"date": "2026-12-27", "rows": [1, 2]}), encoding="utf-8")   # rows 不是物件
        (sub / "notes.json").write_text(json.dumps({"rows": {"1101": [9, 9.0]}}), encoding="utf-8")            # 檔名不是日期
        saved = (bd.SNAP_VOL, list(bd.WARNINGS))
        try:
            bd.SNAP_VOL = td
            got = bd.load_volfill()
            assert got == {"2026-12-30": {"2330": [1, 2.0]}, "2026-12-29": {"2317": [3, 4.0]}}
            assert sum("成交量檔略過" in w for w in bd.WARNINGS) == 2
            bd.SNAP_VOL = None
            assert bd.load_volfill() == {}
            bd.SNAP_VOL = str(Path(td) / "nope")
            assert bd.load_volfill() == {}
        finally:
            bd.SNAP_VOL = saved[0]
            bd.WARNINGS[:] = saved[1]


# ───────────── refresh：觸發 workflow 並等它跑完 ─────────────
def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeGh:
    """假的 gh：第一次 POST 是觸發；之後每次 GET 回傳 runs 清單（由 script 決定每一輪的內容）。"""

    def __init__(self, dispatch_rc=0, polls=()):
        self.dispatch_rc, self.polls, self.calls = dispatch_rc, list(polls), []

    def __call__(self, cmd, cwd, timeout=600, binary=False):
        self.calls.append(cmd)
        if "POST" in cmd:
            return SimpleNamespace(returncode=self.dispatch_rc, stdout="", stderr="HTTP 404: Not Found" if self.dispatch_rc else "")
        txt = self.polls.pop(0) if self.polls else ""
        return SimpleNamespace(returncode=0, stdout=txt, stderr="")


def run_kick(fake, wait=300):
    saved = (rf.run, rf.time.sleep, rf.shutil.which)
    rf.run, rf.time.sleep, rf.shutil.which = fake, (lambda s: None), (lambda n: "/usr/bin/gh")
    try:
        return rf.kick_volume_fill("owner/repo", wait=wait)
    finally:
        rf.run, rf.time.sleep, rf.shutil.which = saved


def test_kick_waits_until_completed_success():
    now = datetime.now(timezone.utc)
    old = f"1\t{iso(now - timedelta(hours=3))}\tcompleted\tsuccess\n"
    mine_running = f"2\t{iso(now)}\tin_progress\t\n" + old
    mine_done = f"2\t{iso(now)}\tcompleted\tsuccess\n" + old
    fake = FakeGh(polls=["", mine_running, mine_done])
    ok, msg = run_kick(fake)
    assert ok and "run 2" in msg
    assert fake.calls[0][:4] == ["/usr/bin/gh", "api", "-X", "POST"] and "volume-day.yml/dispatches" in fake.calls[0][4]
    assert f"ref={rf.VOL_BRANCH}" in fake.calls[0]
    assert not fake.polls                                                    # 三輪都用掉了


def test_kick_reports_failure_conclusion_and_dispatch_errors():
    now = datetime.now(timezone.utc)
    ok, msg = run_kick(FakeGh(polls=[f"3\t{iso(now)}\tcompleted\tfailure\n"]))
    assert not ok and "failure" in msg
    ok, msg = run_kick(FakeGh(dispatch_rc=1))
    assert not ok and "觸發失敗" in msg and "404" in msg


def test_kick_ignores_old_runs_and_times_out():
    now = datetime.now(timezone.utc)
    old = f"1\t{iso(now - timedelta(hours=3))}\tcompleted\tsuccess\n"
    fake = FakeGh(polls=[old] * 5)
    ok, msg = run_kick(fake, wait=0)             # 不等：一輪都不輪詢就逾時
    assert not ok and "還沒跑完" in msg
    # 只有舊的 run（觸發前就跑完的）：不能當成這次的成功
    saved = (rf.run, rf.time.sleep, rf.shutil.which, rf.time.time)
    clock = iter(range(0, 10_000, 100))
    rf.run, rf.time.sleep, rf.shutil.which, rf.time.time = FakeGh(polls=[old] * 50), (lambda s: None), (lambda n: "gh"), (lambda: next(clock))
    try:
        ok, msg = rf.kick_volume_fill("owner/repo", wait=300)
    finally:
        rf.run, rf.time.sleep, rf.shutil.which, rf.time.time = saved
    assert not ok and "還沒跑完" in msg


def test_kick_without_gh_is_soft():
    saved = rf.shutil.which
    rf.shutil.which = lambda n: None
    try:
        ok, msg = rf.kick_volume_fill("owner/repo")
    finally:
        rf.shutil.which = saved
    assert not ok and "gh" in msg


def test_repo_slug_parses_urls():
    def slug_of(url):
        saved = rf.run
        rf.run = lambda cmd, cwd, **kw: SimpleNamespace(returncode=0, stdout=url + "\n", stderr="")
        try:
            return rf.repo_slug(".")
        finally:
            rf.run = saved
    assert slug_of("https://github.com/wei820120-cell/TW-strong") == "wei820120-cell/TW-strong"
    assert slug_of("https://github.com/wei820120-cell/TW-strong.git") == "wei820120-cell/TW-strong"
    assert slug_of("git@github.com:wei820120-cell/TW-strong.git") == "wei820120-cell/TW-strong"
    assert slug_of("http://local_proxy@127.0.0.1:1234/git/wei820120-cell/TW-strong") is None


def test_snapshot_with_no_present_paths_does_not_archive_everything():
    """git archive 沒給路徑會把整個 repo 打包；路徑都不存在時 snapshot 要直接回傳缺的路徑、dest 保持空的。"""
    with tempfile.TemporaryDirectory() as td:
        dest = Path(td) / "snap"
        calls = []
        saved = rf.run

        def fake(cmd, cwd, timeout=600, binary=False):
            calls.append(cmd)
            if "ls-tree" in cmd:
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            raise AssertionError("不該呼叫 git archive")
        rf.run = fake
        try:
            miss = rf.snapshot(".", "origin/x", ["dashboard/volume"], dest)
        finally:
            rf.run = saved
        assert miss == ["dashboard/volume"] and dest.is_dir() and not any(dest.iterdir())


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print("ok", fn.__name__)
    print(f"{len(fns)} passed")
