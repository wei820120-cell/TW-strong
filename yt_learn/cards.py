"""策略卡：影片說了什麼＋原句＋可回測的規則。這裡只負責檢查格式與載入。

一張卡 = 一個可以被驗證或被推翻的說法。不能用資料回測的（選擇權結構、籌碼、新聞面…）也要記成卡，
但 testable=false 並寫明原因，這樣知識不會丟，也不會有人把它當成「回測過」。
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from . import families

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{2,63}$")
VID_RE = re.compile(r"^(?:[A-Za-z0-9_-]{11}|manual-[0-9a-f]{8})$")
STATUS = ("idea", "tested", "candidate", "rejected", "archived")
ORIGIN = ("video", "baseline")


def _date_ok(s) -> bool:
    try:
        datetime.strptime(str(s), "%Y-%m-%d")
        return True
    except ValueError:
        return False


def validate_card(card) -> list[str]:
    errs: list[str] = []
    if not isinstance(card, dict):
        return ["整張卡必須是 JSON 物件"]
    cid = card.get("id", "")
    if not ID_RE.match(str(cid)):
        errs.append("id：英數、點、底線、減號，3～64 字，例如 yt-7RZ9Ctot5No-orb15")
    origin = card.get("origin")
    if origin not in ORIGIN:
        errs.append(f"origin 只能是 {'／'.join(ORIGIN)}")
    for k in ("title", "claim"):
        if not str(card.get(k, "")).strip():
            errs.append(f"{k}：不能空白")
    if card.get("status") not in STATUS:
        errs.append(f"status 只能是 {'／'.join(STATUS)}")
    if origin == "video":
        v = card.get("video")
        if not isinstance(v, dict) or not VID_RE.match(str(v.get("id", ""))):
            errs.append("video.id：要是 11 碼 YouTube 影片 ID（或手貼匯入的 manual-xxxxxxxx）")
        q = card.get("quotes")
        if not isinstance(q, list) or not q:
            errs.append("quotes：影片來源的卡至少要附一句逐字稿原句（含時間戳），不然沒辦法核對")
        else:
            for i, x in enumerate(q):
                if not isinstance(x, dict) or not str(x.get("text", "")).strip():
                    errs.append(f"quotes[{i}].text：不能空白")
                elif x.get("t") is not None and not isinstance(x.get("t"), (int, float)):
                    errs.append(f"quotes[{i}].t：要是秒數或 null")
    if not isinstance(card.get("testable"), bool):
        errs.append("testable：要是 true／false")
    elif card["testable"]:
        _, e = families.normalize_rule(card.get("rule"))
        errs += e
        if origin == "video":
            if not str(card.get("translation_notes", "")).strip():
                errs.append("translation_notes：影片說法怎麼翻成參數要寫下來（每個翻譯選擇都是研究者自由度）")
            if not _date_ok(card.get("frozen_at")):
                errs.append("frozen_at：可回測的影片卡要有凍結日（YYYY-MM-DD），這天之後的資料才算前瞻驗證")
    elif not str(card.get("why_not_testable", "")).strip():
        errs.append("why_not_testable：不可回測要寫原因（例如：沒有選擇權報價資料）")
    if card.get("frozen_at") and not _date_ok(card["frozen_at"]):
        errs.append("frozen_at：格式要 YYYY-MM-DD")
    return errs


def load_cards(*dirs: Path) -> list[tuple[Path, dict]]:
    out = []
    for d in dirs:
        for f in sorted(Path(d).glob("*.json")):
            out.append((f, json.loads(f.read_text(encoding="utf-8"))))
    return out


def card_rule(card: dict) -> dict:
    rule, errs = families.normalize_rule(card["rule"])
    if errs:
        raise ValueError("; ".join(errs))
    return rule
