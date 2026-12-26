"""字幕檔解析：yt-dlp 的 json3／vtt／srt，加上手動貼上的純文字，全部整理成 [{s, d, t}]（開始秒、長度秒、文字）。

純函式、不連網，測試用手寫的小檔案就能涵蓋。
"""
from __future__ import annotations

import json
import re

_TAG = re.compile(r"<[^>]+>")
_NOISE = re.compile(r"[\[［(（]\s*(音樂|音乐|music|applause|掌聲|笑聲|laughter)\s*[\]］)）]", re.I)
_CJK = re.compile(r"[\u3400-\u9fff\u3000-\u303f\uff00-\uffef]")
_CUE = re.compile(r"^(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{3})\s*-->\s*(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{3})")
_TS_ONLY = re.compile(r"^\s*\[?(?:(\d{1,2}):)?(\d{1,3}):(\d{2})\]?\s*$")
_TS_INLINE = re.compile(r"^\s*\[?(?:(\d{1,2}):)?(\d{1,3}):(\d{2})\]?\s+(\S.*)$")


def clean(text: str) -> str:
    t = _TAG.sub("", text or "")
    t = t.replace("\u200b", "").replace("\xa0", " ").replace("\u3000", " ")
    t = _NOISE.sub(" ", t)
    t = re.sub(r"\s*\n\s*", " ", t)
    t = re.sub(r"[ \t]{2,}", " ", t)
    return t.strip()


def join_text(a: str, b: str) -> str:
    """中文字之間不加空白，英文／數字之間加一個。"""
    if not a:
        return b
    if not b:
        return a
    if _CJK.match(a[-1]) or _CJK.match(b[0]):
        return a + b
    return a + " " + b


def _join_all(parts: list[str]) -> str:
    out = ""
    for p in parts:
        out = join_text(out, p)
    return out


def _ts(h, m, s, ms=0) -> float:
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def dedupe(segs: list[dict]) -> list[dict]:
    """去掉自動字幕常見的重複：連續相同、或被前一段完整包含且時間重疊。"""
    res: list[dict] = []
    for sg in segs:
        if res:
            prev = res[-1]
            if sg["t"] == prev["t"]:
                if sg["s"] is not None and prev["s"] is not None:
                    prev["d"] = max(prev["d"], round(sg["s"] + sg["d"] - prev["s"], 2))
                continue
            if (sg["t"] in prev["t"] and sg["s"] is not None and prev["s"] is not None
                    and sg["s"] <= prev["s"] + prev["d"] + 0.01):
                continue
        res.append(dict(sg))
    return res


def parse_json3(text: str) -> list[dict]:
    data = json.loads(text)
    out = []
    for ev in data.get("events", []):
        segs = ev.get("segs")
        start = ev.get("tStartMs")
        if not segs or start is None:
            continue
        t = clean("".join(x.get("utf8", "") for x in segs))
        if not t:
            continue
        out.append({"s": round(start / 1000, 2), "d": round(ev.get("dDurationMs", 0) / 1000, 2), "t": t})
    return dedupe(out)


def parse_vtt(text: str) -> list[dict]:
    """WebVTT 與 SRT 共用（兩者只差時間格式的逗號／句點與 SRT 多一行編號）。
    YouTube 自動字幕是「滾動式」：每個 cue 會重複上一行，所以只留前一個 cue 沒出現過的行。"""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff").split("\n")
    cues, i = [], 0
    while i < len(lines):
        m = _CUE.match(lines[i].strip())
        if not m:
            i += 1
            continue
        start, end = _ts(*m.group(1, 2, 3, 4)), _ts(*m.group(5, 6, 7, 8))
        j, body = i + 1, []
        while j < len(lines) and lines[j].strip() != "":
            body.append(lines[j])
            j += 1
        cues.append((start, end, body))
        i = j
    out, prev_lines = [], set()
    for start, end, body in cues:
        texts = [t for t in (clean(b) for b in body) if t]
        new = [t for t in texts if t not in prev_lines]
        prev_lines = set(texts)
        if not new:
            continue
        out.append({"s": round(start, 2), "d": round(max(0.0, end - start), 2), "t": _join_all(new)})
    return dedupe(out)


def parse_plain(text: str) -> list[dict]:
    """手動貼上的逐字稿。YouTube「顯示轉錄稿」複製出來是「0:12」一行、文字一行交替；
    也接受「0:12 文字」同一行。完全沒有時間戳就每個非空行一段（s=None）。"""
    segs: list[dict] = []
    cur_s, buf = None, []

    def flush():
        nonlocal buf, cur_s
        t = clean(_join_all(buf))
        if t:
            segs.append({"s": cur_s, "d": 0.0, "t": t})
        buf = []

    saw_ts = False
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff").split("\n"):
        line = raw.strip()
        if not line:
            continue
        m = _TS_ONLY.match(line)
        if m:
            flush()
            cur_s = _ts(m.group(1), m.group(2), m.group(3))
            saw_ts = True
            continue
        m = _TS_INLINE.match(line)
        if m:
            flush()
            cur_s = _ts(m.group(1), m.group(2), m.group(3))
            buf = [m.group(4)]
            saw_ts = True
            continue
        if saw_ts:
            buf.append(line)
        else:
            flush()
            buf = [line]
            flush()
    flush()
    # 補上長度：到下一段開始
    for a, b in zip(segs, segs[1:]):
        if a["s"] is not None and b["s"] is not None:
            a["d"] = round(max(0.0, b["s"] - a["s"]), 2)
    return dedupe(segs)


def detect(name: str, text: str) -> str:
    n = (name or "").lower()
    head = text.lstrip("\ufeff").lstrip()[:400]
    if n.endswith(".json3") or n.endswith(".json") or (head.startswith("{") and '"events"' in text[:4000]):
        return "json3"
    if n.endswith(".vtt") or n.endswith(".srt") or head.startswith("WEBVTT") or "-->" in text[:4000]:
        return "vtt"
    return "plain"


def parse_any(name: str, text: str) -> list[dict]:
    kind = detect(name, text)
    if kind == "json3":
        return parse_json3(text)
    if kind == "vtt":
        return parse_vtt(text)
    return parse_plain(text)


def fmt_ts(sec) -> str:
    if sec is None:
        return ""
    s = int(sec)
    h, m, s = s // 3600, s % 3600 // 60, s % 60
    return f"[{h}:{m:02d}:{s:02d}]" if h else f"[{m:02d}:{s:02d}]"


def to_blocks(segs: list[dict], max_sec: float = 25.0, max_chars: int = 180) -> list[dict]:
    """把一句一句的字幕合成約 25 秒一段，方便人讀、也方便引用「第幾分幾秒」。"""
    blocks: list[dict] = []
    cur = None
    for sg in segs:
        if cur is None:
            cur = {"s": sg["s"], "t": sg["t"]}
            continue
        too_long = len(cur["t"]) >= max_chars
        too_old = sg["s"] is not None and cur["s"] is not None and sg["s"] - cur["s"] >= max_sec
        if too_long or too_old:
            blocks.append(cur)
            cur = {"s": sg["s"], "t": sg["t"]}
        else:
            cur["t"] = join_text(cur["t"], sg["t"])
    if cur:
        blocks.append(cur)
    return blocks


def render_text(meta: dict, segs: list[dict]) -> str:
    head = [
        f"# {meta.get('title') or meta.get('id')}",
        f"- 影片：{meta.get('url', '')}",
        f"- 頻道：{meta.get('channel') or '（未知）'}　上傳日：{meta.get('upload_date') or '（未知）'}",
        f"- 字幕：{meta.get('lang') or '?'}／{ {'manual': '人工字幕', 'auto': '自動字幕（可能有錯字、數字要回頭核對）', 'paste': '手動貼上'}.get(meta.get('kind'), meta.get('kind')) }",
        "",
    ]
    body = []
    for b in to_blocks(segs):
        ts = fmt_ts(b["s"])
        body.append((ts + " " if ts else "") + b["t"])
    return "\n".join(head + body) + "\n"
