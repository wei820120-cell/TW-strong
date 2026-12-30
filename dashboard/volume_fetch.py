#!/usr/bin/env python3
"""抓證交所（上市）與櫃買中心（上櫃）最近一個交易日的全部個股成交股數、成交金額，存成 dashboard/volume/<資料日期>.json。

為什麼有這支：台股情報中心「選股組」要顯示每檔的當日成交量。Market- 上線版的盤後報告選股表沒有這兩欄，
而雲端工作階段連不到證交所／櫃買，所以由 GitHub Actions（.github/workflows/volume-day.yml）去抓官方盤後行情、存進這個 repo；
refresh.py 再用 git 抓回來，build_data.py --vol 補進選股表。報告哪天自己帶了「成交量(張)」「成交(億)」，以報告為準，這裡只補空的。

來源和 Market- 盤後報告用的是同一份（Market- market_intel/fetchers/tw_daily.py 的 fetch_day_all）：
  上市 https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL          （Code、TradeVolume＝成交股數、TradeValue＝成交金額、Date）
  上櫃 https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes   （SecuritiesCompanyCode、TradingShares、TransactionAmount、Date）

輸出 {"date": "2026-12-30", "rows": {"2330": [張, 億], ...}}
  張＝成交股數 ÷ 1000 四捨五入；億＝成交金額 ÷ 1e8 取小數 2 位（和報告的「成交量(張)」「成交(億)」同口徑）。
  只收一般股、特別股、ETF 的代號（權證不收）。上市、上櫃的資料日期可能不同（一邊還沒更新）：各存進自己日期的檔；
  同一天的檔已經有就合併，同代號以新抓的為準。檔案不放時間戳記，內容沒變就不會產生 commit。

只用標準函式庫（GitHub 的 runner 不必裝套件）。結束碼：0＝至少一邊抓到且存好（或內容沒變）；1＝兩邊都沒抓到可用的資料。
用法：python3 dashboard/volume_fetch.py [--out dashboard/volume] [--keep 60] [--dry]
"""
import argparse
import json
import re
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36")

TWSE_URL = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"
TPEX_URL = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes"
# (市場, 網址, 代號欄位, 成交股數欄位, 成交金額欄位, 最少筆數)：筆數低於最少就當成抓壞了、不存（免得半份資料蓋掉好資料）
MARKETS = [
    ("上市", TWSE_URL, ("Code", "證券代號"), ("TradeVolume", "成交股數"), ("TradeValue", "成交金額"), 600),
    ("上櫃", TPEX_URL, ("SecuritiesCompanyCode", "代號"), ("TradingShares", "成交股數"), ("TransactionAmount", "成交金額"), 400),
]
CODE_RE = re.compile(r"\d{4}[A-Z]?|00\d{3,4}[A-Z]?")        # 一般股、特別股（2882A）、ETF（00878、006208、00679B）；權證等排除
FILE_RE = re.compile(r"\d{4}-\d{2}-\d{2}\.json")


def pick(row, *names):
    """依序找欄位名稱（忽略前後空白）；找不到再用「包含」比對（和 Market- utils.pick 同一套）。"""
    stripped = {str(k).strip(): v for k, v in row.items()}
    for n in names:
        if n in stripped:
            return stripped[n]
    for n in names:
        for k, v in stripped.items():
            if n in k:
                return v
    return None


def to_float(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "")
    if s in ("", "-", "--", "---", "N/A", "null", "None"):
        return None
    m = re.search(r"[-+]?\d+(?:\.\d+)?", s)
    return float(m.group(0)) if m else None


def iso_date(rows):
    """原始行情列裡的資料日期（民國 1151230 或西元 20261230、2026-12-30 都行）→ YYYY-MM-DD；找不到回傳 None。"""
    for r in rows[:5]:
        raw = str(pick(r, "Date", "日期") or "").strip().replace("/", "").replace("-", "")
        if raw.isdigit() and len(raw) == 7:
            return f"{int(raw[:3]) + 1911}-{raw[3:5]}-{raw[5:7]}"
        if raw.isdigit() and len(raw) == 8:
            return f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}"
    return None


def parse_rows(rows, code_names, vol_names, val_names):
    """原始行情列 → {代號: [張, 億]}。沒有成交股數的列（停牌、無成交）略過；成交金額缺就留 None。"""
    out = {}
    for r in rows:
        code = str(pick(r, *code_names) or "").strip()
        if not CODE_RE.fullmatch(code):
            continue
        shares = to_float(pick(r, *vol_names))
        if shares is None:
            continue
        value = to_float(pick(r, *val_names))
        out[code] = [int(round(shares / 1000)), None if value is None else round(value / 1e8, 2)]
    return out


def get_json(url, tries=3, timeout=45):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8-sig"))
        except Exception as e:  # noqa: BLE001
            last = e
            print(f"  抓取失敗（第 {i + 1} 次）：{type(e).__name__}: {e}", flush=True)
            if i < tries - 1:
                time.sleep(3 * (i + 1))
    raise last


def collect(fetch=get_json):
    """兩個市場各抓一次 → ({日期: {代號: [張, 億]}}, 訊息清單)。fetch 可替換（測試用）。"""
    msgs, got = [], []                    # got：(市場, 日期或 None, {代號: [張, 億]})
    for name, url, cn, vn, tn, min_rows in MARKETS:
        try:
            raw = fetch(url)
        except Exception as e:  # noqa: BLE001
            msgs.append(f"{name}行情抓不到（{type(e).__name__}）")
            continue
        if not isinstance(raw, list):
            msgs.append(f"{name}行情格式不對（不是陣列）")
            continue
        rows = parse_rows(raw, cn, vn, tn)
        if len(rows) < min_rows:
            msgs.append(f"{name}行情只有 {len(rows)} 檔（最少要 {min_rows}），當成抓壞了、不存")
            continue
        got.append((name, iso_date(raw), rows))
    known = [d for _, d, _ in got if d]
    by_date = {}
    for name, d, rows in got:
        if not d:
            if not known:
                msgs.append(f"{name}行情沒有資料日期，不知道該存哪一天，不存")
                continue
            d = max(known)
            msgs.append(f"{name}行情沒有資料日期，先當成和另一邊同一天（{d}）")
        by_date.setdefault(d, {}).update(rows)
        msgs.append(f"{name}：{d} 共 {len(rows)} 檔")
    return by_date, msgs


def write_day(outdir, d, rows, dry=False):
    """存 <outdir>/<d>.json（已有就合併、同代號以新的為準）；內容有變才寫。回傳 (有變?, 檔內筆數)。"""
    path = Path(outdir) / f"{d}.json"
    merged = {}
    if path.exists():
        try:
            merged = dict(json.loads(path.read_text(encoding="utf-8")).get("rows") or {})
        except Exception:  # noqa: BLE001
            merged = {}
    before = dict(merged)
    merged.update(rows)
    if merged == before and path.exists():
        return False, len(merged)
    if not dry:
        Path(outdir).mkdir(parents=True, exist_ok=True)
        lines = [f'"{c}":{json.dumps(merged[c], separators=(",", ":"))}' for c in sorted(merged)]
        text = '{"date":"%s","rows":{\n%s\n}}\n' % (d, ",\n".join(lines))
        json.loads(text)                  # 寫之前先確認讀得回來
        tmp = path.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
    return True, len(merged)


def prune(outdir, keep):
    """只留最新 keep 個日期檔。回傳刪掉的檔名。"""
    files = sorted(p for p in Path(outdir).glob("*.json") if FILE_RE.fullmatch(p.name))
    gone = []
    for p in files[:-keep] if keep > 0 else []:
        p.unlink()
        gone.append(p.name)
    return gone


def main(argv=None):
    ap = argparse.ArgumentParser(description="抓證交所／櫃買最近一個交易日的個股成交量，存成 JSON（台股情報中心選股組用）")
    ap.add_argument("--out", default=str(HERE / "volume"), help="輸出目錄（預設 dashboard/volume）")
    ap.add_argument("--keep", type=int, default=60, help="最多保留幾個日期檔（預設 60）")
    ap.add_argument("--dry", action="store_true", help="只印結果、不寫檔")
    a = ap.parse_args(argv)
    by_date, msgs = collect()
    for m in msgs:
        print(m)
    if not by_date:
        print("VOLUME FAILED：兩邊都沒有可用的資料")
        return 1
    changed = []
    for d in sorted(by_date):
        did, n = write_day(a.out, d, by_date[d], dry=a.dry)
        print(f"{d}：{'寫入' if did else '沒變'}（檔內 {n} 檔）{'［試跑，沒存］' if a.dry and did else ''}")
        if did:
            changed.append(d)
    if not a.dry and Path(a.out).exists():
        for name in prune(a.out, a.keep):
            print("刪掉過舊的", name)
    print(f"VOLUME OK dates={','.join(sorted(by_date))} changed={','.join(changed) or '-'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
