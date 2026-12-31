#!/usr/bin/env python3
"""meeting_check.py（每日會議頁的資料檢查）的單元測試。不連網、不碰任何 repo 以外的東西。
pytest 或直接 python3 都能跑：python3 dashboard/dev/test_meeting_check.py"""
import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import meeting_check as mc  # noqa: E402

FIX = json.loads((HERE / "meeting_fixture.json").read_text(encoding="utf-8"))


def errs_of(doc):
    return mc.check(doc, len(json.dumps(doc)))[0]


def has(errs, needle):
    return any(needle in e for e in errs)


def test_fixture_is_valid_and_stats():
    errs, st = mc.check(FIX, 1000)
    assert errs == [], errs
    assert st == {"meetings": 3, "ideas": 7, "latest": "2026-12-31"}


def test_top_level_shape():
    assert has(errs_of([]), "最外層")
    d = copy.deepcopy(FIX); d["v"] = 2
    assert has(errs_of(d), "v 必須是 1")
    d = copy.deepcopy(FIX); d["built"] = "2026-12-31"
    assert has(errs_of(d), "built")
    d = copy.deepcopy(FIX); d["meetings"] = {}
    assert has(errs_of(d), "meetings 必須是清單")
    d = copy.deepcopy(FIX); d["ideas"] = "x"
    assert has(errs_of(d), "ideas 必須是清單")


def test_meeting_dates_unique_and_valid():
    d = copy.deepcopy(FIX); d["meetings"][1]["d"] = "2026-12-31"
    assert has(errs_of(d), "重複")
    d = copy.deepcopy(FIX); d["meetings"][0]["d"] = "2026-13-40"
    assert has(errs_of(d), "有效日期")
    d = copy.deepcopy(FIX); d["meetings"][0]["at"] = "7pm"
    assert has(errs_of(d), ".at")


def test_at_most_30_meetings():
    d = copy.deepcopy(FIX)
    d["meetings"] = [dict(copy.deepcopy(FIX["meetings"][2]), d=f"2026-11-{n:02d}") for n in range(1, 31)] + [dict(copy.deepcopy(FIX["meetings"][2]), d="2026-12-01")]
    assert has(errs_of(d), "超過 30 筆")
    d["meetings"] = d["meetings"][:30]
    assert errs_of(d) == []


def test_group_rules():
    d = copy.deepcopy(FIX); d["meetings"][0]["groups"][0]["id"] = "ghost"
    assert has(errs_of(d), "不是已知組別")
    d = copy.deepcopy(FIX); d["meetings"][0]["groups"][1]["id"] = "futures"
    assert has(errs_of(d), "重複")
    d = copy.deepcopy(FIX); d["meetings"][0]["groups"][0]["state"] = "angry"
    assert has(errs_of(d), ".state")
    d = copy.deepcopy(FIX); d["meetings"][0]["groups"][0]["ideas"] = ["i-999"]
    assert has(errs_of(d), "不存在的想法")
    d = copy.deepcopy(FIX); d["meetings"][0]["groups"][0]["said"] = "字" * 421
    assert has(errs_of(d), "太長")
    d = copy.deepcopy(FIX); d["meetings"][0]["groups"] = d["meetings"][0]["groups"] * 2
    assert has(errs_of(d), "太多筆")


def test_ask_rules():
    d = copy.deepcopy(FIX); d["meetings"][0]["asks"][0]["kind"] = "催促"
    assert has(errs_of(d), ".kind")
    d = copy.deepcopy(FIX); d["meetings"][0]["asks"][0]["from"] = ["ghost"]
    assert has(errs_of(d), ".from")
    d = copy.deepcopy(FIX); d["meetings"][0]["asks"][0]["t"] = ""
    assert has(errs_of(d), "asks[0].t")


def test_idea_rules():
    d = copy.deepcopy(FIX); d["ideas"][1]["id"] = "i-001"
    assert has(errs_of(d), "id 重複")
    d = copy.deepcopy(FIX); d["ideas"][0]["tag"] = "吐槽"
    assert has(errs_of(d), ".tag")
    d = copy.deepcopy(FIX); d["ideas"][0]["status"] = "maybe"
    assert has(errs_of(d), ".status")
    d = copy.deepcopy(FIX); d["ideas"][0]["from"] = "ghost"
    assert has(errs_of(d), ".from")
    d = copy.deepcopy(FIX); d["ideas"][0]["first"] = "12/31"
    assert has(errs_of(d), ".first")
    d = copy.deepcopy(FIX); d["ideas"][0]["upd"] = "2026-12-01"
    assert has(errs_of(d), "早於 first")
    d = copy.deepcopy(FIX); d["ideas"][0]["title"] = "字" * 81
    assert has(errs_of(d), "太長")


def test_forbidden_content_is_rejected_everywhere():
    for bad, label in [("寄到 someone@example.com 就好", "email"), ("看 https://claude.ai/artifact/abc", "網址"),
                       ("識別碼 12345678-1234-4234-8234-123456789abc", "UUID"), ("session_01ABCdefGHIjkl 說", "工作階段"),
                       ("x@relay.example.org", "email")]:
        d = copy.deepcopy(FIX); d["meetings"][0]["opening"] = bad
        assert has(errs_of(d), "不該出現的內容"), label
        d = copy.deepcopy(FIX); d["ideas"][0]["note"] = bad
        assert has(errs_of(d), "不該出現的內容"), label
        d = copy.deepcopy(FIX); d["meetings"][0]["asks"][0]["ctx"] = bad
        assert has(errs_of(d), "不該出現的內容"), label
    d = copy.deepcopy(FIX); d["meetings"][0]["opening"] = "看 @tetsu_chang_ 的 Threads、12:52 輪"   # 一般的 @ 帳號、時間不算
    assert errs_of(d) == []


def test_size_limit():
    errs, _ = mc.check(FIX, mc.MAX_BYTES + 1)
    assert has(errs, "檔案太大")


def test_cli_exit_codes_and_messages():
    script = str(HERE.parent / "meeting_check.py")
    ok = subprocess.run([sys.executable, script, str(HERE / "meeting_fixture.json")], capture_output=True, text=True)
    assert ok.returncode == 0 and ok.stdout.startswith("MEETING OK meetings=3 ideas=7 latest=2026-12-31"), ok.stdout
    with tempfile.TemporaryDirectory() as t:
        bad = Path(t) / "m.json"
        d = copy.deepcopy(FIX); d["meetings"][0]["groups"][0]["id"] = "ghost"
        bad.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        r = subprocess.run([sys.executable, script, str(bad)], capture_output=True, text=True)
        assert r.returncode == 1 and "MEETING FAILED" in r.stdout and "ghost" in r.stdout, r.stdout
        bad.write_text("{not json", encoding="utf-8")
        r = subprocess.run([sys.executable, script, str(bad)], capture_output=True, text=True)
        assert r.returncode == 1 and "MEETING FAILED" in r.stdout
        r = subprocess.run([sys.executable, script, str(Path(t) / "missing.json")], capture_output=True, text=True)
        assert r.returncode == 1 and "MEETING FAILED" in r.stdout
    r = subprocess.run([sys.executable, script], capture_output=True, text=True)
    assert r.returncode == 2


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print("ok", fn.__name__)
    print(f"{len(fns)} passed")
