#!/usr/bin/env python3
"""台股情報中心「每日會議」頁的資料檢查（data/meeting.json）。

這個檔案**不進版控**：會議紀錄含使用者的待決事項與各組內部討論，只放私人 Artifact（發布成 data/meeting.json），
本機的工作副本放在工作階段的暫存資料夾。這支腳本只檢查格式與「不該出現的東西」，發布前跑一次：

    python3 dashboard/meeting_check.py <meeting.json 的路徑>

輸出 `MEETING OK …`（結束碼 0）或 `MEETING FAILED` ＋逐條原因（結束碼 1）；失敗就不要發布。

格式（v=1）：
  {"v": 1, "built": "YYYY-MM-DD HH:MM",
   "meetings": [   # 一天一筆，最多 30 筆；頁面自己按日期新→舊排
     {"d": "YYYY-MM-DD", "at": "HH:MM"(可省), "opening": "統籌開場白", "highlights": ["今天的重點", …],
      "groups": [{"id": 組別, "state": idea|same|busy|wait|none, "said": "大意轉述", "ideas": [想法 id, …]}, …],
      "asks": [{"t": "等你處理的事", "ctx": "背景", "kind": 要決定|要你動手|要你確認, "from": [組別, …]}, …],
      "actions": ["統籌今天做了什麼", …], "closing": "收尾"}],
   "ideas": [      # 想法板：各組提過的想法與進度，跨天累積
     {"id": "i-001", "title": "…", "detail": "…"(可省), "from": 組別, "tag": 想法|要幫忙|卡關|要問使用者,
      "first": "YYYY-MM-DD", "upd": "YYYY-MM-DD", "status": new|talking|wait|queued|done|shelved, "note": "統籌看法／進度"}]}
組別 id：futures 台海期權、trade 進出場、news 新聞組、research 研究組、picks 選股組、learn 學習組、lead 統籌。

不該出現的東西（email、私人網址、UUID、工作階段 id）一律擋下；每個欄位有字數上限，避免整段貼課程原文或長篇文章。
"""
import json
import re
import sys
from datetime import datetime
from pathlib import Path

GROUP_IDS = {"futures", "trade", "news", "research", "picks", "learn", "lead"}
GSTATE = {"idea", "same", "busy", "wait", "none"}
ISTATE = {"new", "talking", "wait", "queued", "done", "shelved"}
TAGS = {"想法", "要幫忙", "卡關", "要問使用者"}
KINDS = {"要決定", "要你動手", "要你確認"}
MAX_MEETINGS = 30
MAX_BYTES = 300_000
LIM = {"opening": 300, "highlight": 200, "said": 420, "ask_t": 120, "ask_ctx": 300, "action": 200, "closing": 240,
       "title": 80, "detail": 300, "note": 300}
LIST_MAX = {"highlights": 6, "groups": 8, "asks": 8, "actions": 10}
FORBID = [
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "email 位址"),
    (re.compile(r"claude\.ai/(?:artifact|code|chat)", re.I), "私人頁面或工作階段的網址"),
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I), "UUID（疑似頁面識別碼）"),
    (re.compile(r"\bsession_[0-9A-Za-z]{8,}"), "工作階段 id"),
]
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
BUILT = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
CLOCK = re.compile(r"^\d{2}:\d{2}$")


def _date_ok(s):
    if not isinstance(s, str) or not DATE.match(s):
        return False
    try:
        datetime.strptime(s, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def _walk_strings(x, path="$"):
    if isinstance(x, str):
        yield path, x
    elif isinstance(x, dict):
        for k, v in x.items():
            yield from _walk_strings(v, f"{path}.{k}")
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from _walk_strings(v, f"{path}[{i}]")


def check(doc, raw_size=0):
    """回傳 (errors, stats)。errors 空＝可以發布。"""
    errs = []

    def need_str(obj, key, where, limit=None, required=True):
        v = obj.get(key)
        if v is None:
            if required:
                errs.append(f"{where}.{key} 缺少")
            return None
        if not isinstance(v, str) or (required and not v.strip()):
            errs.append(f"{where}.{key} 必須是非空字串")
            return None
        if limit and len(v) > limit:
            errs.append(f"{where}.{key} 太長（{len(v)} 字，上限 {limit}）")
        return v

    def need_list(obj, key, where):
        v = obj.get(key, [])
        if not isinstance(v, list):
            errs.append(f"{where}.{key} 必須是清單")
            return []
        if key in LIST_MAX and len(v) > LIST_MAX[key]:
            errs.append(f"{where}.{key} 太多筆（{len(v)}，上限 {LIST_MAX[key]}）")
        return v

    if not isinstance(doc, dict):
        return ["最外層必須是物件"], {}
    if doc.get("v") != 1:
        errs.append("v 必須是 1")
    if not (isinstance(doc.get("built"), str) and BUILT.match(doc["built"])):
        errs.append("built 必須是 'YYYY-MM-DD HH:MM'")
    meetings, ideas = doc.get("meetings"), doc.get("ideas")
    if not isinstance(meetings, list):
        errs.append("meetings 必須是清單")
        meetings = []
    if not isinstance(ideas, list):
        errs.append("ideas 必須是清單")
        ideas = []
    if len(meetings) > MAX_MEETINGS:
        errs.append(f"meetings 超過 {MAX_MEETINGS} 筆（{len(meetings)}）；請把最舊的移掉")

    idea_ids = set()
    for k, i in enumerate(ideas):
        w = f"ideas[{k}]"
        if not isinstance(i, dict):
            errs.append(f"{w} 必須是物件")
            continue
        iid = need_str(i, "id", w)
        if iid in idea_ids:
            errs.append(f"{w}.id 重複：{iid}")
        idea_ids.add(iid)
        need_str(i, "title", w, LIM["title"])
        need_str(i, "detail", w, LIM["detail"], required=False)
        need_str(i, "note", w, LIM["note"], required=False)
        if i.get("from") not in GROUP_IDS:
            errs.append(f"{w}.from 不是已知組別：{i.get('from')!r}")
        if i.get("tag") not in TAGS:
            errs.append(f"{w}.tag 必須是 {'／'.join(sorted(TAGS))} 其中之一：{i.get('tag')!r}")
        if i.get("status") not in ISTATE:
            errs.append(f"{w}.status 必須是 {'／'.join(sorted(ISTATE))} 其中之一：{i.get('status')!r}")
        if not _date_ok(i.get("first")):
            errs.append(f"{w}.first 必須是有效日期 YYYY-MM-DD")
        if "upd" in i and not _date_ok(i.get("upd")):
            errs.append(f"{w}.upd 必須是有效日期 YYYY-MM-DD")
        if _date_ok(i.get("first")) and _date_ok(i.get("upd")) and i["upd"] < i["first"]:
            errs.append(f"{w}.upd 早於 first")

    seen_days = set()
    for k, m in enumerate(meetings):
        w = f"meetings[{k}]"
        if not isinstance(m, dict):
            errs.append(f"{w} 必須是物件")
            continue
        d = m.get("d")
        if not _date_ok(d):
            errs.append(f"{w}.d 必須是有效日期 YYYY-MM-DD")
        elif d in seen_days:
            errs.append(f"{w}.d 重複：{d}（一天只能有一筆）")
        else:
            seen_days.add(d)
        if "at" in m and not (isinstance(m["at"], str) and CLOCK.match(m["at"])):
            errs.append(f"{w}.at 必須是 'HH:MM'")
        need_str(m, "opening", w, LIM["opening"])
        need_str(m, "closing", w, LIM["closing"], required=False)
        for n, t in enumerate(need_list(m, "highlights", w)):
            if not isinstance(t, str) or not t.strip() or len(t) > LIM["highlight"]:
                errs.append(f"{w}.highlights[{n}] 必須是 1～{LIM['highlight']} 字的字串")
        for n, t in enumerate(need_list(m, "actions", w)):
            if not isinstance(t, str) or not t.strip() or len(t) > LIM["action"]:
                errs.append(f"{w}.actions[{n}] 必須是 1～{LIM['action']} 字的字串")
        gids = set()
        for n, g in enumerate(need_list(m, "groups", w)):
            gw = f"{w}.groups[{n}]"
            if not isinstance(g, dict):
                errs.append(f"{gw} 必須是物件")
                continue
            if g.get("id") not in GROUP_IDS:
                errs.append(f"{gw}.id 不是已知組別：{g.get('id')!r}")
            elif g["id"] in gids:
                errs.append(f"{gw}.id 重複：{g['id']}")
            else:
                gids.add(g["id"])
            if g.get("state") not in GSTATE:
                errs.append(f"{gw}.state 必須是 {'／'.join(sorted(GSTATE))} 其中之一：{g.get('state')!r}")
            need_str(g, "said", gw, LIM["said"], required=False)
            refs = g.get("ideas", [])
            if not isinstance(refs, list):
                errs.append(f"{gw}.ideas 必須是清單")
                refs = []
            for r in refs:
                if r not in idea_ids:
                    errs.append(f"{gw}.ideas 參照到不存在的想法：{r!r}")
        for n, a in enumerate(need_list(m, "asks", w)):
            aw = f"{w}.asks[{n}]"
            if not isinstance(a, dict):
                errs.append(f"{aw} 必須是物件")
                continue
            need_str(a, "t", aw, LIM["ask_t"])
            need_str(a, "ctx", aw, LIM["ask_ctx"], required=False)
            if a.get("kind") not in KINDS:
                errs.append(f"{aw}.kind 必須是 {'／'.join(sorted(KINDS))} 其中之一：{a.get('kind')!r}")
            frm = a.get("from", [])
            if not isinstance(frm, list) or any(x not in GROUP_IDS for x in frm):
                errs.append(f"{aw}.from 必須是已知組別 id 的清單")

    for path, s in _walk_strings(doc):
        for rx, label in FORBID:
            if rx.search(s):
                errs.append(f"{path} 含有不該出現的內容（{label}）")
    if raw_size > MAX_BYTES:
        errs.append(f"檔案太大（{raw_size} bytes，上限 {MAX_BYTES}）")
    latest = max(seen_days) if seen_days else None
    return errs, {"meetings": len(meetings), "ideas": len(ideas), "latest": latest}


def main(argv):
    if len(argv) != 2 or argv[1] in ("-h", "--help"):
        print(__doc__)
        return 2
    p = Path(argv[1])
    try:
        raw = p.read_bytes()
        doc = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError) as e:
        print(f"MEETING FAILED\n  - 讀不到或不是 JSON：{e}")
        return 1
    errs, st = check(doc, len(raw))
    if errs:
        print("MEETING FAILED")
        for e in errs:
            print("  - " + e)
        return 1
    print(f"MEETING OK meetings={st['meetings']} ideas={st['ideas']} latest={st['latest']} bytes={len(raw)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
