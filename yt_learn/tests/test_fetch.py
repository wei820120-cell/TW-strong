import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

from yt_learn import fetch, importer

VID = "7RZ9Ctot5No"
J3 = json.dumps({"events": [{"tStartMs": 0, "dDurationMs": 2000, "segs": [{"utf8": "今天來講開盤區間突破"}]},
                            {"tStartMs": 2000, "dDurationMs": 2000, "segs": [{"utf8": "停損設三十點"}]}]}, ensure_ascii=False)


def _outdir(cmd):
    return Path(cmd[cmd.index("-o") + 1]).parent


def make_runner(info, sub_lang=None, blocked_clients=(), sub_text=J3, calls=None):
    """假的 yt-dlp：依指令寫出 info.json 或字幕檔。"""
    def run(cmd, capture_output=True, text=True, timeout=0):
        if calls is not None:
            calls.append(cmd)
        client = None
        if "--extractor-args" in cmd:
            client = cmd[cmd.index("--extractor-args") + 1].split("=")[-1]
        d = _outdir(cmd)
        if "--write-info-json" in cmd:
            if client in blocked_clients or (None in blocked_clients and client is None):
                return SimpleNamespace(returncode=1, stdout="", stderr="ERROR: Sign in to confirm you're not a bot")
            (d / f"{VID}.info.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        lang = cmd[cmd.index("--sub-langs") + 1]
        if sub_lang == lang:
            (d / f"{VID}.{lang}.json3").write_text(sub_text, encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout="", stderr="")
    return run


INFO = {"id": VID, "title": "台指期教學", "channel": "某頻道", "upload_date": "20261220", "duration": 600,
        "live_status": "not_live", "subtitles": {}, "automatic_captions": {"zh-Hant": [{"ext": "json3"}], "zh-TW-orig": [{"ext": "json3"}]}}


def test_choose_caption_priority():
    assert fetch.choose_caption({"subtitles": {"en": [1], "zh-TW": [1]}, "automatic_captions": {"zh-TW-orig": [1]}}) == ("zh-TW", "manual")
    assert fetch.choose_caption({"subtitles": {}, "automatic_captions": {"en-orig": [1], "zh-Hant-orig": [1], "zh-Hant": [1]}}) == ("zh-Hant-orig", "auto")
    assert fetch.choose_caption({"subtitles": {}, "automatic_captions": {"en": [1], "zh-TW": [1]}}) == ("zh-TW", "auto")
    assert fetch.choose_caption({"subtitles": {}, "automatic_captions": {}}) is None
    assert fetch.choose_caption({}) is None


def test_fetch_ok_writes_json_and_txt(tmp_path):
    r = fetch.fetch_one(VID, tmp_path, run=make_runner(INFO, sub_lang="zh-TW-orig"), sleep=lambda s: None, use_api=False)
    assert r["status"] == "ok", r
    rec = json.loads((tmp_path / f"{VID}.json").read_text(encoding="utf-8"))
    assert rec["title"] == "台指期教學" and rec["kind"] == "auto" and rec["lang"] == "zh-TW-orig"
    assert [s["t"] for s in rec["segments"]] == ["今天來講開盤區間突破", "停損設三十點"]
    txt = (tmp_path / f"{VID}.txt").read_text(encoding="utf-8")
    assert "[00:00] 今天來講開盤區間突破" in txt and "停損設三十點" in txt


def test_fetch_retries_next_client_when_blocked(tmp_path):
    calls = []
    r = fetch.fetch_one(VID, tmp_path, run=make_runner(INFO, sub_lang="zh-TW-orig", blocked_clients=(None,), calls=calls),
                        sleep=lambda s: None, use_api=False)
    assert r["status"] == "ok" and r["tries"][0]["status"] == "blocked"
    assert any("player_client=tv" in " ".join(c) for c in calls)


def test_fetch_all_blocked(tmp_path):
    runner = make_runner(INFO, blocked_clients=(None, "tv", "web_safari", "mweb", "android_vr"))
    r = fetch.fetch_one(VID, tmp_path, run=runner, sleep=lambda s: None, use_api=False)
    assert r["status"] == "blocked" and len(r["tries"]) == 5
    assert not (tmp_path / f"{VID}.json").exists()


def test_fetch_no_captions_live_and_unavailable(tmp_path):
    no = dict(INFO, subtitles={}, automatic_captions={})
    assert fetch.fetch_one(VID, tmp_path, run=make_runner(no), sleep=lambda s: None, use_api=False)["status"] == "no_captions"
    live = dict(INFO, live_status="is_live")
    assert fetch.fetch_one(VID, tmp_path, run=make_runner(live), sleep=lambda s: None, use_api=False)["status"] == "live"

    def gone(cmd, **kw):
        return SimpleNamespace(returncode=1, stdout="", stderr="ERROR: Video unavailable. This video is private")
    r = fetch.fetch_one(VID, tmp_path, run=gone, sleep=lambda s: None, use_api=False)
    assert r["status"] == "unavailable" and len(r["tries"]) == 1


def test_fetch_missing_ytdlp(tmp_path):
    def missing(cmd, **kw):
        raise FileNotFoundError("yt-dlp")
    r = fetch.fetch_one(VID, tmp_path, run=missing, sleep=lambda s: None, use_api=False)
    assert r["status"] == "error" and "沒有安裝" in r["message"]


def test_classify_and_log(tmp_path):
    assert fetch.classify_error("HTTP Error 429: Too Many Requests") == "blocked"
    assert fetch.classify_error("Private video") == "unavailable"
    assert fetch.classify_error("boom") == "error"
    d = tmp_path / "transcripts"
    fetch.append_log(d, [{"id": VID, "status": "ok", "message": "m"}])
    log = json.loads((tmp_path / "fetch_log.json").read_text(encoding="utf-8"))
    assert log[-1]["id"] == VID and log[-1]["status"] == "ok"


def test_import_file_plain_and_srt(tmp_path):
    f = tmp_path / "t.txt"
    f.write_text("0:00\n大家好\n0:05\n今天講突破\n", encoding="utf-8")
    out = tmp_path / "out"
    r = importer.import_file(f, out, url=f"https://youtu.be/{VID}", title="手貼")
    assert r["id"] == VID and r["segments"] == 2
    rec = json.loads((out / f"{VID}.json").read_text(encoding="utf-8"))
    assert rec["kind"] == "paste" and rec["title"] == "手貼"
    r2 = importer.import_file(f, out)           # 沒有連結 → manual-雜湊
    assert r2["id"].startswith("manual-") and len(r2["id"]) == 15
