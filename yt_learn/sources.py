"""影片清單：從 sources.txt 讀連結／影片 ID，統一成 11 碼影片 ID。"""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be", "www.youtu.be",
          "youtube-nocookie.com", "www.youtube-nocookie.com"}


def video_id(text: str) -> str | None:
    """從連結或字串取出 11 碼影片 ID；認不出來回 None（也是擋掉亂塞字串的第一道關）。"""
    s = (text or "").strip()
    if not s:
        return None
    if _ID.match(s):
        return s
    if "://" not in s:
        s = "https://" + s
    try:
        u = urlparse(s)
    except ValueError:
        return None
    host = (u.hostname or "").lower()
    if host not in _HOSTS:
        return None
    if host.endswith("youtu.be"):
        cand = u.path.strip("/").split("/")[0]
    else:
        q = parse_qs(u.query)
        if q.get("v"):
            cand = q["v"][0]
        else:
            parts = [x for x in u.path.split("/") if x]
            cand = parts[1] if len(parts) >= 2 and parts[0] in ("live", "shorts", "embed", "v") else ""
    return cand if _ID.match(cand or "") else None


def canonical_url(vid: str) -> str:
    return f"https://www.youtube.com/watch?v={vid}"


def parse_lines(lines) -> list[dict]:
    """每行：連結或 ID，後面可用「｜」或「|」接備註；# 開頭是註解。重複的只留第一個。
    一行也可以用空白放多個連結（Actions 手動輸入用），備註套用在該行每一個。"""
    out, seen = [], set()
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = re.split(r"\s*[|｜]\s*", line, maxsplit=1)
        head = parts[0]
        note = parts[1].strip() if len(parts) > 1 else ""
        for tok in head.split():
            vid = video_id(tok)
            if vid and vid not in seen:
                seen.add(vid)
                out.append({"id": vid, "url": canonical_url(vid), "note": note})
    return out


def read_sources(path: Path) -> list[dict]:
    p = Path(path)
    if not p.exists():
        return []
    return parse_lines(p.read_text(encoding="utf-8").splitlines())
