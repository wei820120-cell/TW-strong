import json

from yt_learn import captions as c
from yt_learn import sources as s


def test_video_id_variants():
    vid = "7RZ9Ctot5No"
    for t in [f"https://www.youtube.com/watch?v={vid}", f"youtu.be/{vid}?t=5", f"https://www.youtube.com/live/{vid}?si=x",
              f"https://m.youtube.com/watch?feature=share&v={vid}", vid, f"https://www.youtube.com/shorts/{vid}"]:
        assert s.video_id(t) == vid, t
    for bad in ["", "https://evil.com/watch?v=" + vid, "$(rm -rf /)", "https://www.youtube.com/watch?v=short", "abc"]:
        assert s.video_id(bad) is None, bad


def test_parse_lines_comments_notes_dedupe():
    got = s.parse_lines(["# 註解", "7RZ9Ctot5No ｜ 直播", "https://youtu.be/7RZ9Ctot5No", "", "abcdefghijk yyyyyyyyyyy | 多個", "垃圾 ; rm"])
    assert [g["id"] for g in got] == ["7RZ9Ctot5No", "abcdefghijk", "yyyyyyyyyyy"]
    assert got[0]["note"] == "直播" and got[1]["note"] == "多個"


def test_json3_skips_empty_noise_and_duplicates():
    j3 = json.dumps({"events": [
        {"tStartMs": 0, "dDurationMs": 1000},
        {"tStartMs": 160, "dDurationMs": 4960, "segs": [{"utf8": "大家"}, {"utf8": "好 今天", "tOffsetMs": 320}]},
        {"tStartMs": 4960, "dDurationMs": 10, "segs": [{"utf8": "\n"}]},
        {"tStartMs": 5000, "dDurationMs": 3000, "segs": [{"utf8": "[音樂]"}]},
        {"tStartMs": 5200, "dDurationMs": 3000, "segs": [{"utf8": "來看台指期"}]},
        {"tStartMs": 5300, "dDurationMs": 1000, "segs": [{"utf8": "台指期"}]}]}, ensure_ascii=False)
    assert c.parse_json3(j3) == [{"s": 0.16, "d": 4.96, "t": "大家好 今天"}, {"s": 5.2, "d": 3.0, "t": "來看台指期"}]


def test_vtt_rolling_captions_dedupe():
    vtt = ("WEBVTT\nKind: captions\nLanguage: zh-TW\n\n"
           "00:00:00.160 --> 00:00:02.000 align:start position:0%\n大家好<00:00:01.000><c> 今天</c>\n\n"
           "00:00:02.000 --> 00:00:02.010\n大家好 今天\n \n\n"
           "00:00:02.010 --> 00:00:04.000\n大家好 今天\n我們來看<c>台指期</c>\n\n"
           "00:00:04.000 --> 00:00:06.000\n我們來看台指期\n停損三十點\n")
    got = c.parse_vtt(vtt)
    assert [g["t"] for g in got] == ["大家好 今天", "我們來看台指期", "停損三十點"]
    assert got[1]["s"] == 2.01


def test_srt_and_plain():
    srt = "1\n00:00:01,000 --> 00:00:03,500\n第一句\n\n2\n00:00:03,500 --> 00:00:05,000\n第二句\n"
    assert [g["t"] for g in c.parse_vtt(srt)] == ["第一句", "第二句"]
    plain = c.parse_plain("0:00\n大家好\n0:05\n今天講突破\n1:02:03 很長的影片")
    assert [(g["s"], g["t"]) for g in plain] == [(0.0, "大家好"), (5.0, "今天講突破"), (3723.0, "很長的影片")]
    nots = c.parse_plain("沒有時間戳第一行\n第二行")
    assert [g["s"] for g in nots] == [None, None]


def test_detect_and_render():
    assert c.detect("x.json3", "{}") == "json3" and c.detect("a.vtt", "") == "vtt" and c.detect("a.txt", "hello") == "plain"
    txt = c.render_text({"id": "abc", "url": "u", "lang": "zh-TW", "kind": "auto", "title": "標題"},
                        c.parse_plain("0:00\n大家好\n0:30\n今天講突破"))
    assert txt.startswith("# 標題") and "[00:00] 大家好" in txt and "[00:30] 今天講突破" in txt and "自動字幕" in txt
    assert c.join_text("台指期", "突破") == "台指期突破" and c.join_text("MA", "20") == "MA 20"
