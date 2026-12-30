#!/usr/bin/env python3
"""台股情報中心：每日更新用（唯讀）。

做的事：
  1. 抓最新資料：git fetch Market- main 與 TW-strong 台海期權資料分支（只 fetch；不推任何東西、不連別的網站）。
     唯一的例外是成交量：TW-strong 開發分支上有 volume-day workflow 的話，會用 gh api 觸發它一次（它在 GitHub 上抓證交所／櫃買的
     最近一個交易日行情、存進 dashboard/volume/ 並推回同一個分支——雲端這邊自己連不到那兩個網站），等它跑完再 fetch。
     沒有 workflow、gh 不能用、觸發失敗、逾時都只是一則 NOTE，不擋更新（選股表的成交量欄顯示「—」）。--no-volume-fill 可關掉。
  2. 用 git archive 把需要的檔案攤成快照（dashboard/_snap/；成交量檔在 _snap/vol/）
  3. 呼叫 build_data.py 整理成 dashboard/data/*.json
  4. 自我檢查（每組資料的筆數、最新日期）；通過的檔案列在最後的 PUBLISH 區塊
發布（Artifact）要由 Claude 做；這支腳本不發布，也不動任何 repo 的分支。

結束碼：0＝有檔案可以發布（OK 或 PARTIAL）；2＝抓不到資料（Market- fetch 失敗或複本不存在）；3＝整理後沒有一份可用的檔案。
用法：python3 dashboard/refresh.py [--mkt-repo /home/user/market-] [--tw-repo REPO] [--no-fetch] [--anchor YYYY-MM-DD] [--now 'YYYY-MM-DD HH:MM']
"""
import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
TPE = timezone(timedelta(hours=8))
def _default_mkt_repo():
    """Market- 的本機複本：環境變數 DASH_MKT_REPO 優先；沒設就找 add_repo 慣用的 /home/user/market-（新容器），再找舊的 /home/user/-。"""
    env = os.environ.get("DASH_MKT_REPO")
    if env:
        return env
    for p in ("/home/user/market-", "/home/user/-"):
        if os.path.isdir(os.path.join(p, ".git")):
            return p
    return "/home/user/market-"


MKT_DEFAULT = _default_mkt_repo()                                       # Market- 的本機複本
TW_DATA_BRANCH = "claude/cool-hamilton-caqjaw"                          # 台海期權資料分支（history/ticks）
MKT_PATHS = ["state/futures_ticks", "state/futures_log.json", "state/market_stress.json", "state/trade", "state/cards_sent.json",
             "reports", "research/index.json", "research/data"]
TW_PATHS = ["history/ticks"]
VOL_BRANCH = "claude/funny-goodall-fft1u6"                              # 成交量檔所在的 TW-strong 開發分支（volume-day workflow 推回的就是這個分支）
VOL_WORKFLOW = ".github/workflows/volume-day.yml"
VOL_PATHS = ["dashboard/volume"]
# 各檔案的最低筆數（低於就當成整理失敗、不發布，頁面沿用上一次的舊檔）
MIN_ROWS = {"futures.json": 10, "ledger.json": 5, "picks.json": 5, "news.json": 50, "taiex.json": 3, "research.json": 20}
GROUP_FILES = {"futures": ["futures.json"], "ledger": ["ledger.json"], "reports": ["picks.json", "news.json", "taiex.json"],
               "research": ["research.json"], "trade": ["trade.json"]}
ENV = dict(os.environ, GIT_TERMINAL_PROMPT="0")


def run(cmd, cwd, timeout=600, binary=False):
    return subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=not binary, timeout=timeout, env=ENV)


def fetch(repo, ref, tries=3):
    """git fetch（失敗重試；回傳 (成功?, 訊息)）。"""
    msg = ""
    for i in range(tries):
        try:
            p = run(["git", "fetch", "-q", "origin", ref], repo, timeout=180)
        except subprocess.TimeoutExpired:
            msg = "逾時"
            p = None
        if p is not None and p.returncode == 0:
            return True, ""
        if p is not None:
            msg = (p.stderr or p.stdout or "").strip()[:300]
        if i < tries - 1:
            time.sleep(5 * (i + 1))
    return False, msg


def head_info(repo, ref):
    sha = run(["git", "rev-parse", "--short=9", ref], repo).stdout.strip()
    ts = run(["git", "log", "-1", "--format=%cI", ref], repo).stdout.strip()
    return sha, ts


def tpe(ts):
    """ISO 時間字串（可能是 UTC 或別的時區）→ 台北時間 'YYYY-MM-DD HH:MM'。"""
    try:
        return datetime.fromisoformat(ts).astimezone(TPE).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return ts[:16]


def snapshot(repo, ref, paths, dest):
    """git archive → dest（先清空）。只收 ref 裡存在的路徑（git archive 遇到不存在的路徑會整個失敗）。"""
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    ls = run(["git", "-c", "core.quotepath=false", "ls-tree", "--name-only", ref, "--", *paths], repo)
    present = [p for p in ls.stdout.split("\n") if p]
    missing = [p for p in paths if p not in present]
    if not present:                 # 一個路徑都沒有：不能呼叫 git archive（沒給路徑會把整個 repo 都打包）
        return missing
    p = run(["git", "archive", "--format=tar", ref, "--", *present], repo, binary=True)
    if p.returncode != 0:
        raise RuntimeError("git archive 失敗：" + p.stderr.decode("utf-8", "replace")[:300])
    with tarfile.open(fileobj=io.BytesIO(p.stdout)) as t:
        try:
            t.extractall(dest, filter="data")
        except TypeError:           # 舊版 Python 沒有 filter 參數
            t.extractall(dest)
    return missing


def repo_slug(repo):
    """git remote origin 的網址 → 'owner/name'（認不出來就回 None）。"""
    url = (run(["git", "remote", "get-url", "origin"], repo).stdout or "").strip()
    m = re.search(r"github\.com[:/]+([^/]+)/([^/]+?)(?:\.git)?/?$", url)
    return f"{m.group(1)}/{m.group(2)}" if m else None


def has_volume_workflow(repo, ref):
    """ref 上有沒有 volume-day workflow（還沒推上去就整段略過，行為和以前完全一樣）。"""
    ls = run(["git", "ls-tree", "--name-only", ref, "--", VOL_WORKFLOW], repo)
    return VOL_WORKFLOW in ls.stdout.split("\n")


def kick_volume_fill(slug, wait=300):
    """觸發 volume-day workflow（在 GitHub 上抓證交所／櫃買最近一個交易日的成交量、推回開發分支），等它跑完。
    回傳 (成功?, 訊息)。任何失敗都只是一則訊息，不擋更新（選股表那幾欄顯示「—」）。"""
    gh = shutil.which("gh")
    if not gh:
        return False, "找不到 gh，沒觸發"
    t0 = datetime.now(timezone.utc) - timedelta(seconds=60)
    wf = f"repos/{slug}/actions/workflows/volume-day.yml"
    try:
        p = run([gh, "api", "-X", "POST", f"{wf}/dispatches", "-f", f"ref={VOL_BRANCH}"], HERE, timeout=60)
    except Exception as e:
        return False, f"觸發失敗：{type(e).__name__}"
    if p.returncode != 0:
        return False, "觸發失敗：" + ((p.stderr or p.stdout or "").strip()[:160] or f"gh 結束碼 {p.returncode}")
    deadline, last = time.time() + wait, None
    while time.time() < deadline:
        time.sleep(10)
        try:
            q = run([gh, "api", f"{wf}/runs?event=workflow_dispatch&branch={VOL_BRANCH}&per_page=5", "--jq",
                     '.workflow_runs[] | [.id,.created_at,.status,.conclusion] | @tsv'], HERE, timeout=60)
        except Exception:
            continue
        for line in (q.stdout or "").splitlines():
            rid, created, status, concl = (line.split("\t") + ["", "", "", ""])[:4]
            try:
                ts = datetime.fromisoformat(created.replace("Z", "+00:00"))
            except ValueError:
                continue
            if ts >= t0:                   # 這次觸發的那一筆（最新的、在觸發之後建立的）
                last = rid
                if status == "completed":
                    return concl == "success", f"run {rid} 結束：{concl}"
                break
    return False, f"等了 {wait} 秒還沒跑完（run {last}）"


def main():
    ap = argparse.ArgumentParser(description="台股情報中心每日更新（唯讀；唯一例外見 kick_volume_fill）")
    ap.add_argument("--mkt-repo", default=MKT_DEFAULT, help="Market- 的本機複本路徑（預設：環境變數 DASH_MKT_REPO，或 /home/user/market-、/home/user/-）")
    ap.add_argument("--tw-repo", default=str(HERE.parent), help="TW-strong 的本機複本路徑（預設＝這個檔案所在的 repo）")
    ap.add_argument("--no-fetch", action="store_true", help="不 fetch，直接用本機已有的 origin/main（測試用；也不觸發成交量抓取）")
    ap.add_argument("--no-volume-fill", action="store_true", help="不觸發成交量抓取（volume-day workflow）；分支上已經有的成交量檔照用")
    ap.add_argument("--anchor", help="日期窗最後一天 YYYY-MM-DD（測試用；預設台北今天）")
    ap.add_argument("--now", help="'YYYY-MM-DD HH:MM' 台北時間（測試用）")
    a = ap.parse_args()
    mkt_repo, tw_repo = Path(a.mkt_repo), Path(a.tw_repo)
    out = HERE / "data"

    if not (mkt_repo / ".git").exists():
        print(f"REFRESH FAILED：找不到 Market- 的本機複本 {mkt_repo}。請先用 add_repo 附加 wei820120-cell/Market-、clone 好，再用 --mkt-repo 指定路徑。")
        return 2

    notes = []
    if not a.no_fetch:
        ok, msg = fetch(mkt_repo, "main")
        if not ok:
            print(f"REFRESH FAILED：Market- main fetch 失敗（{msg}）；不發布，免得把舊資料當成新的。")
            return 2
        ok, msg = fetch(tw_repo, TW_DATA_BRANCH)
        if not ok:
            notes.append(f"台海期權資料分支 fetch 失敗（{msg}），改用本機已有的版本")
        # 成交量：開發分支上有 volume-day workflow 才會做（還沒推上去＝這一段完全不動作）
        ok, msg = fetch(tw_repo, VOL_BRANCH)
        if not ok:
            notes.append(f"成交量檔所在分支 fetch 失敗（{msg}），改用本機已有的版本")
        elif not a.no_volume_fill and has_volume_workflow(tw_repo, f"origin/{VOL_BRANCH}"):
            slug = repo_slug(tw_repo)
            if slug:
                ok_v, msg_v = kick_volume_fill(slug)
                notes.append(f"成交量抓取（GitHub Actions）：{msg_v}")
                fetch(tw_repo, VOL_BRANCH)           # workflow 會把新的成交量檔推回這個分支，再 fetch 一次
            else:
                notes.append("認不出 TW-strong 的 GitHub 網址，沒觸發成交量抓取")
    mkt_ref, tw_ref = "origin/main", f"origin/{TW_DATA_BRANCH}"
    try:
        mkt_sha, mkt_ts = head_info(mkt_repo, mkt_ref)
        tw_sha, tw_ts = head_info(tw_repo, tw_ref)
        if not mkt_sha or not tw_sha:
            raise RuntimeError("讀不到 origin/main 或資料分支的 commit")
        miss_m = snapshot(mkt_repo, mkt_ref, MKT_PATHS, HERE / "_snap" / "mkt")
        miss_t = snapshot(tw_repo, tw_ref, TW_PATHS, HERE / "_snap" / "tw")
        # 研究庫 .md 檔名開頭是日期；存一份檔名清單，build_data 用它算「題材第一次研究是哪天」
        rdir = HERE / "_snap" / "mkt" / "research"
        rdir.mkdir(parents=True, exist_ok=True)
        ls = run(["git", "-c", "core.quotepath=false", "ls-tree", "--name-only", mkt_ref, "research/"], mkt_repo)
        (rdir / "_files.txt").write_text(ls.stdout, encoding="utf-8")
    except Exception as e:
        print(f"REFRESH FAILED：攤快照失敗（{type(e).__name__}: {e}）")
        return 2
    for tag, miss in (("Market-", miss_m), ("TW-strong", miss_t)):
        if miss:
            notes.append(f"{tag} 快照缺這些路徑：{', '.join(miss)}")
    # 成交量檔（選填；攤不出來就當沒有，選股表那兩欄顯示「—」）
    vol_dir = HERE / "_snap" / "vol"
    try:
        miss_v = snapshot(tw_repo, f"origin/{VOL_BRANCH}", VOL_PATHS, vol_dir)
    except Exception as e:
        miss_v = VOL_PATHS
        shutil.rmtree(vol_dir, ignore_errors=True)
        notes.append(f"成交量檔快照失敗（{type(e).__name__}），選股表沒有成交量")
    else:
        if miss_v and has_volume_workflow(tw_repo, f"origin/{VOL_BRANCH}"):
            notes.append("成交量檔還沒有（volume-day 沒跑成功？），選股表沒有成交量")

    src = {"Market- main": f"{mkt_sha}（{tpe(mkt_ts)}）", "台海期權資料分支": f"{tw_sha}（{tpe(tw_ts)}）"}
    cmd = [sys.executable, str(HERE / "build_data.py"), "--mkt", str(HERE / "_snap" / "mkt"), "--tw", str(HERE / "_snap" / "tw"),
           "--out", str(out), "--src", json.dumps(src, ensure_ascii=False)]
    if a.anchor:
        cmd += ["--anchor", a.anchor]
    if a.now:
        cmd += ["--now", a.now]
    if vol_dir.is_dir() and any(vol_dir.rglob("*.json")):
        cmd += ["--vol", str(vol_dir)]
    p = run(cmd, HERE)
    print(p.stdout.rstrip())
    if p.stderr.strip():
        print("--- build_data stderr（尾端）---")
        print(p.stderr.strip()[-1800:])
    try:
        meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    except Exception as e:
        print(f"REFRESH FAILED：build_data 沒產生 meta.json（{type(e).__name__}: {e}）")
        return 3

    # ── 自我檢查：每個檔案讀得回來、筆數夠 ──
    ok_files, skipped = [], []
    for g in meta.get("failed", []):
        for fn in GROUP_FILES.get(g, []):
            skipped.append((fn, f"整理失敗（{g}）"))
    for fn in meta.get("files", []):
        if fn == "meta.json" or any(fn == s[0] for s in skipped):
            continue
        try:
            obj = json.loads((out / fn).read_text(encoding="utf-8"))
        except Exception as e:
            skipped.append((fn, f"讀不回來（{type(e).__name__}）"))
            continue
        if fn == "trade.json":
            if not (isinstance(obj, dict) and all(k in obj for k in ("real", "paper", "review", "cards"))):
                skipped.append((fn, "缺欄位"))
                continue
        elif fn in MIN_ROWS and len(obj) < MIN_ROWS[fn]:
            skipped.append((fn, f"只有 {len(obj)} 筆（最低 {MIN_ROWS[fn]}）"))
            continue
        ok_files.append(fn)

    # 讓頁面知道哪些沒更新
    meta["files"] = ok_files + ["meta.json"]
    meta["failed"] = sorted({*meta.get("failed", []), *[s[0].replace(".json", "") for s in skipped]})
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # ── 新鮮度（只提醒，不擋發布）──
    anchor = date.fromisoformat(meta["anchor"])
    for k, label in (("report", "盤後報告"), ("futures", "期貨日盤"), ("research", "研究庫")):
        d = (meta.get("latest") or {}).get(k)
        if d and anchor.weekday() < 5 and (anchor - date.fromisoformat(d)).days > 3:
            notes.append(f"{label}最新只到 {d}，比今天（{anchor}）落後超過 3 天")
        if not d:
            notes.append(f"{label}沒有任何資料")
    try:
        age = datetime.now(TPE) - datetime.fromisoformat(mkt_ts)
        notes.append(f"Market- main 最新 commit {tpe(mkt_ts)}（{int(age.total_seconds() // 3600)} 小時前）")
    except Exception:
        pass
    new_today = 0
    try:
        new_today = sum(1 for r in json.loads((out / "research.json").read_text(encoding="utf-8")) if r["d"] == meta["anchor"])
    except Exception:
        pass
    vs = meta.get("vol") or {}
    if vs:       # 選股表有成交量的檔數（最近兩個有報告的日子）
        notes.append("選股表成交量：" + "、".join(f"{d[5:]} {v[0]}/{v[1]} 檔" for d, v in list(vs.items())[-2:]))

    for n in notes:
        print("NOTE", n)
    for fn, why in skipped:
        print(f"SKIPPED {fn}：{why}")
    if not ok_files:
        print("REFRESH FAILED：沒有任何檔案通過檢查")
        return 3
    print(f"SUMMARY 期貨到 {meta['latest'].get('futures')}、報告到 {meta['latest'].get('report')}、研究庫 {meta['counts'].get('research')} 檔（今天新增 {new_today}）、新聞 {meta['counts'].get('news')} 則")
    print(f"REFRESH {'OK' if not skipped else 'PARTIAL'} built={meta['built']} anchor={meta['anchor']} files={len(ok_files) + 1}")
    print(f"PUBLISH_PAGE {HERE / 'index.html'}")
    print(f"PUBLISH_ROOT {HERE}")
    print("PUBLISH_FILES " + json.dumps({f"data/{fn}": f"data/{fn}" for fn in meta["files"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
