"""抓逐字稿。要連 YouTube，所以只能在 GitHub Actions 或使用者自己的電腦上跑（雲端工作階段連不到 youtube.com）。

順序：yt-dlp（依序換幾種 player client，因為 YouTube 常擋資料中心 IP）→ youtube-transcript-api 備援。
每支影片結果只會是這幾種狀態之一（寫進 data/fetch_log.json，不會讓整批失敗）：
  ok／skipped（已經有了）／blocked（被 YouTube 擋）／no_captions／unavailable／live（直播中或未開始）／error
"""
from __future__ import annotations

import glob
import json
import re
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import captions
from .sources import canonical_url

TZ8 = timezone(timedelta(hours=8))
LANG_PRIORITY = ["zh-TW", "zh-Hant", "zh-HK", "zh", "zh-CN", "zh-Hans", "en"]
CLIENTS: list[str | None] = [None, "tv", "web_safari", "mweb", "android_vr"]
BLOCK_PAT = re.compile(r"Sign in to confirm|not a bot|HTTP Error 429|Too Many Requests|RequestBlocked|IpBlocked|"
                       r"blocking requests from your IP|HTTP Error 403", re.I)
GONE_PAT = re.compile(r"Video unavailable|Private video|This video is (?:not available|private)|has been removed|"
                      r"members-only|Join this channel|account associated with this video has been terminated|"
                      r"is not a valid URL|Incomplete YouTube ID", re.I)


def now_iso() -> str:
    return datetime.now(TZ8).isoformat(timespec="seconds")


def classify_error(text: str) -> str:
    if GONE_PAT.search(text or ""):
        return "unavailable"
    if BLOCK_PAT.search(text or ""):
        return "blocked"
    return "error"


def choose_caption(info: dict) -> tuple[str, str] | None:
    """從 yt-dlp 的 info 挑字幕：人工字幕 > 原語言自動字幕（-orig）> 一般自動字幕；中文優先、英文墊底。
    回傳 (語言代碼, 'manual' 或 'auto')；沒有字幕回 None。"""
    subs = info.get("subtitles") or {}
    auto = info.get("automatic_captions") or {}
    for lang in LANG_PRIORITY:
        if subs.get(lang):
            return lang, "manual"
    for lang in sorted(subs):
        if lang.startswith("zh") and subs[lang]:
            return lang, "manual"
    orig = [k for k in auto if k.endswith("-orig") and auto[k]]
    for pref in ("zh", "en"):
        for k in sorted(orig):
            if k.startswith(pref):
                return k, "auto"
    for lang in LANG_PRIORITY:
        if auto.get(lang):
            return lang, "auto"
    for lang in sorted(auto):
        if lang.startswith("zh") and auto[lang]:
            return lang, "auto"
    return None


def _ytdlp_cmd(args: list[str], client: str | None, cookies: str | None) -> list[str]:
    cmd = ["yt-dlp", "--no-warnings", "--no-playlist", "--ignore-no-formats-error", "--socket-timeout", "30",
           "--retries", "2", "--no-cache-dir", "--skip-download"]
    if client:
        cmd += ["--extractor-args", f"youtube:player_client={client}"]
    if cookies:
        cmd += ["--cookies", cookies]
    return cmd + args


def _info(run, vid: str, tmp: Path, client, cookies) -> tuple[dict | None, str]:
    cmd = _ytdlp_cmd(["--write-info-json", "-o", str(tmp / "%(id)s.%(ext)s"), canonical_url(vid)], client, cookies)
    try:
        r = run(cmd, capture_output=True, text=True, timeout=240)
    except FileNotFoundError:
        return None, "yt-dlp 沒有安裝"
    except subprocess.TimeoutExpired:
        return None, "yt-dlp 逾時"
    f = tmp / f"{vid}.info.json"
    if f.exists():
        try:
            return json.loads(f.read_text(encoding="utf-8")), ""
        except ValueError:
            pass
    return None, ((r.stderr or "") + (r.stdout or ""))[-600:]


def _sub(run, vid: str, tmp: Path, client, cookies, lang: str, kind: str) -> tuple[Path | None, str]:
    flag = "--write-subs" if kind == "manual" else "--write-auto-subs"
    cmd = _ytdlp_cmd([flag, "--sub-langs", lang, "--sub-format", "json3/vtt/best",
                      "-o", str(tmp / "%(id)s.%(ext)s"), canonical_url(vid)], client, cookies)
    try:
        r = run(cmd, capture_output=True, text=True, timeout=240)
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        return None, str(e)
    files = [Path(p) for p in glob.glob(str(tmp / f"{vid}.{lang}.*")) if not p.endswith(".info.json")]
    files.sort(key=lambda p: (p.suffix != ".json3", p.suffix != ".vtt"))
    return (files[0] if files else None), ((r.stderr or "") + (r.stdout or ""))[-600:]


def _transcript_api(vid: str) -> tuple[list[dict] | None, str, str, str]:
    """備援：youtube-transcript-api（沒裝或被擋就回 None）。回傳 (segs, lang, kind, 錯誤訊息)。"""
    try:
        from youtube_transcript_api import YouTubeTranscriptApi  # type: ignore
    except Exception as e:  # noqa: BLE001
        return None, "", "", f"youtube-transcript-api 沒有安裝：{e}"
    try:
        if hasattr(YouTubeTranscriptApi, "fetch"):
            ft = YouTubeTranscriptApi().fetch(vid, languages=LANG_PRIORITY)
            segs = [{"s": round(x.start, 2), "d": round(x.duration, 2), "t": captions.clean(x.text)} for x in ft]
            lang = getattr(ft, "language_code", "") or ""
            kind = "auto" if getattr(ft, "is_generated", True) else "manual"
        else:
            raw = YouTubeTranscriptApi.get_transcript(vid, languages=LANG_PRIORITY)
            segs = [{"s": round(x["start"], 2), "d": round(x["duration"], 2), "t": captions.clean(x["text"])} for x in raw]
            lang, kind = "", "auto"
        segs = captions.dedupe([s for s in segs if s["t"]])
        return (segs or None), lang, kind, ("" if segs else "字幕是空的")
    except Exception as e:  # noqa: BLE001
        return None, "", "", f"{type(e).__name__}: {str(e)[:300]}"


def write_transcript(out_dir: Path, meta: dict, segs: list[dict]) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    rec = dict(meta)
    rec["fetched_at"] = meta.get("fetched_at") or now_iso()
    rec["chars"] = sum(len(s["t"]) for s in segs)
    rec["segments"] = segs
    p = out_dir / f"{meta['id']}.json"
    # 一段一行，git diff 好讀
    head = json.dumps({k: v for k, v in rec.items() if k != "segments"}, ensure_ascii=False)[:-1]
    body = ",\n".join(json.dumps(s, ensure_ascii=False, separators=(",", ":")) for s in segs)
    p.write_text(head + ',"segments":[\n' + body + "\n]}\n", encoding="utf-8")
    (out_dir / f"{meta['id']}.txt").write_text(captions.render_text(rec, segs), encoding="utf-8")
    return p


def has_transcript(out_dir: Path, vid: str) -> bool:
    return (Path(out_dir) / f"{vid}.json").exists()


def fetch_one(vid: str, out_dir: Path, run=subprocess.run, clients=None, cookies: str | None = None,
              sleep=time.sleep, use_api: bool = True) -> dict:
    """抓一支影片；永遠回傳結果字典（不丟例外）。"""
    clients = CLIENTS if clients is None else clients
    res = {"id": vid, "status": "error", "message": "", "tries": []}
    tmp = Path(tempfile.mkdtemp(prefix="ytl_"))
    try:
        info, ok_client = None, None
        for client in clients:
            info, err = _info(run, vid, tmp, client, cookies)
            if info:
                ok_client = client
                break
            st = classify_error(err)
            res["tries"].append({"client": client or "default", "status": st, "err": err[-200:]})
            res["status"], res["message"] = st, err[-300:]
            if st == "unavailable" or "沒有安裝" in err:
                break
            sleep(2)
        meta = {"id": vid, "url": canonical_url(vid), "title": "", "channel": "", "upload_date": "", "duration": 0}
        if info:
            ls = info.get("live_status")
            meta.update(title=info.get("title") or "", channel=info.get("channel") or info.get("uploader") or "",
                        upload_date=info.get("upload_date") or "", duration=info.get("duration") or 0)
            if ls in ("is_live", "is_upcoming"):
                res.update(status="live", message="直播中或尚未開始，結束後才有字幕；之後再抓一次")
                return res
            ch = choose_caption(info)
            if ch is None:
                res.update(status="no_captions", message="這支影片沒有字幕（人工與自動都沒有）")
            else:
                lang, kind = ch
                f, err = _sub(run, vid, tmp, ok_client, cookies, lang, kind)
                segs = captions.parse_any(f.name, f.read_text(encoding="utf-8")) if f else []
                if segs:
                    meta.update(lang=lang, kind=kind, source="yt-dlp")
                    write_transcript(out_dir, meta, segs)
                    res.update(status="ok", message=f"{lang}／{kind}／{len(segs)} 段", segments=len(segs))
                    return res
                res["tries"].append({"client": ok_client or "default", "status": classify_error(err), "err": err[-200:]})
                res.update(status=classify_error(err), message=err[-300:] or "字幕下載不到")
        if use_api and res["status"] in ("blocked", "error", "no_captions"):
            segs, lang, kind, err = _transcript_api(vid)
            if segs:
                meta.update(lang=lang, kind=kind, source="youtube-transcript-api")
                write_transcript(out_dir, meta, segs)
                res.update(status="ok", message=f"{lang}／{kind}／{len(segs)} 段（備援）", segments=len(segs))
                return res
            res["tries"].append({"client": "transcript-api", "status": classify_error(err), "err": err[-200:]})
            if res["status"] == "error" and classify_error(err) == "blocked":
                res["status"] = "blocked"
        return res
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def append_log(out_dir: Path, results: list[dict], keep: int = 200) -> None:
    p = Path(out_dir).parent / "fetch_log.json"
    old = []
    if p.exists():
        try:
            old = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            old = []
    stamp = now_iso()
    for r in results:
        old.append({"at": stamp, "id": r["id"], "status": r["status"], "message": (r.get("message") or "")[:200]})
    p.write_text(json.dumps(old[-keep:], ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
