"""手動匯入逐字稿：雲端抓不到、Actions 也被擋時，使用者可以直接把逐字稿貼成檔案交給我們。

支援：YouTube「顯示轉錄稿」複製出來的純文字、.srt、.vtt、yt-dlp 的 .json3。
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from . import captions
from .fetch import now_iso, write_transcript
from .sources import canonical_url, video_id


def import_file(path: Path, out_dir: Path, url: str = "", title: str = "", channel: str = "",
                lang: str = "zh-TW") -> dict:
    p = Path(path)
    text = p.read_text(encoding="utf-8-sig")
    segs = captions.parse_any(p.name, text)
    if not segs:
        raise ValueError(f"{p.name} 解析不出任何字幕內容")
    vid = video_id(url) if url else None
    if vid is None:
        vid = "manual-" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
    meta = {"id": vid, "url": canonical_url(vid) if not vid.startswith("manual-") else (url or ""),
            "title": title, "channel": channel, "upload_date": "", "duration": 0,
            "lang": lang, "kind": "paste", "source": "import", "fetched_at": now_iso()}
    write_transcript(Path(out_dir), meta, segs)
    return {"id": vid, "segments": len(segs), "chars": sum(len(s["t"]) for s in segs)}
