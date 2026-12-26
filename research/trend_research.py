"""台指期日 K 趨勢跟隨研究（只做研究，不下單）。

用法
  python research/trend_research.py --taifex-csv 期交所下載的.csv [更多.csv ...]
  python research/trend_research.py --daily-csv 日K.csv        # 欄位要有 日期、開盤、最高、最低、收盤（XQ 匯出、Excel 另存 csv 都可以）
  python research/trend_research.py --synthetic                # 只跑測試資料，確認程式沒壞

做法（事先寫死，不事後挑）
- 報酬：一律用「每日報酬率」（百分比），所以大台、小台、微台都一樣；成本用「單邊幾點」換算成報酬率。
- 策略（只做多；空手時報酬 0）：
    donchian：收盤創 N 日新高就進場，跌破 M 日低點（M＝N／2）就出場；可選再加 200 日均線過濾
    ma：收盤在 N 日均線之上持有，之下空手
    tsmom：過去 N 日報酬為正就持有，部位大小＝目標波動度／近期波動度（上限 1 倍，不加槓桿）
    darvas：箱型突破（Darvas box）：箱頂＝創新高後連續 K 天沒被超過的最高價，箱底＝箱頂確定後連續 K 天沒被跌破的最低價；
            收盤突破箱頂進場，跌破箱底（再留 0.5% 緩衝）出場；持有中遇到更高的新箱子，停損跟著上移（K＝3，另測 5）
- 訊號用「當天收盤」判斷，隔天才有部位（不偷看未來）。
- 驗證：前 60% 的年份選參數（看 Calmar＝年化報酬／最大回落），後 40% 只看樣本外；同時印出整張參數表，看附近的參數是不是差不多。
- 和買進持有比較。
"""
from __future__ import annotations

import argparse
import itertools
import sys

import numpy as np
import pandas as pd

COST_PTS_PER_SIDE = 3.0        # 手續費＋滑價，單邊幾「指數點」（大台一點 200 元，3 點＝600 元太保守；微台 3 點＝30 元；這裡是指數點，與口數無關）


# ---------------------------------------------------------------- 讀資料

def read_taifex_csv(paths: list[str]) -> pd.DataFrame:
    """期交所「期貨每日交易行情」下載檔：一般交易時段、TX、取每天最近月的合約，報酬用「同一個合約前一天收盤」算，避開換月缺口。"""
    frames = []
    for p in paths:
        for enc in ("utf-8-sig", "big5", "cp950"):
            try:
                frames.append(pd.read_csv(p, encoding=enc, thousands=",", index_col=False, low_memory=False))
                break
            except UnicodeDecodeError:
                continue
    df = pd.concat(frames, ignore_index=True)
    df.columns = [str(c).strip() for c in df.columns]
    df = df[df["契約"].astype(str).str.strip() == "TX"]
    if "交易時段" in df.columns:
        df = df[df["交易時段"].fillna("一般").astype(str).str.contains("一般")]       # 舊年份沒有這欄（合併後是空值）＝只有一般時段
    df = df[~df["到期月份(週別)"].astype(str).str.contains("/")]          # 去掉價差單
    df = df[~df["到期月份(週別)"].astype(str).str.contains("W")]          # 去掉週選
    for c in ("開盤價", "最高價", "最低價", "收盤價"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["收盤價"])
    df["date"] = pd.to_datetime(df["交易日期"].astype(str).str.replace("/", "-"))
    df["month"] = df["到期月份(週別)"].astype(str).str.strip()
    df = df.sort_values(["date", "month"])
    prev_close = df.set_index(["date", "month"])["收盤價"]
    rows = []
    dates = sorted(df["date"].unique())
    for i, d in enumerate(dates):
        day = df[df["date"] == d]
        near = day.iloc[0]                                              # 月份字串由小到大 → 最近月
        ret = np.nan
        if i > 0 and (dates[i - 1], near["month"]) in prev_close.index:
            ret = near["收盤價"] / prev_close[(dates[i - 1], near["month"])] - 1
        rows.append({"date": d, "open": near["開盤價"], "high": near["最高價"], "low": near["最低價"], "close": near["收盤價"], "ret": ret, "volume": pd.to_numeric(near.get("成交量"), errors="coerce")})
    out = pd.DataFrame(rows).set_index("date")
    return out.dropna(subset=["ret"])


def read_daily_csv(path: str) -> pd.DataFrame:
    for enc in ("utf-8-sig", "big5", "cp950"):
        try:
            df = pd.read_csv(path, encoding=enc, thousands=",")
            break
        except UnicodeDecodeError:
            continue
    df.columns = [str(c).strip() for c in df.columns]
    pick = lambda *names: next(c for c in df.columns if any(n in c.lower() for n in names))   # noqa: E731
    out = pd.DataFrame({"date": pd.to_datetime(df[pick("日期", "date", "時間")].astype(str).str.replace("/", "-")),
                        "open": pd.to_numeric(df[pick("開盤", "open")], errors="coerce"), "high": pd.to_numeric(df[pick("最高", "high")], errors="coerce"),
                        "low": pd.to_numeric(df[pick("最低", "low")], errors="coerce"), "close": pd.to_numeric(df[pick("收盤", "close")], errors="coerce")})
    out = out.dropna().sort_values("date").set_index("date")
    out["ret"] = out["close"].pct_change()
    return out.dropna()


def synthetic(n: int = 3000, seed: int = 1) -> pd.DataFrame:
    r = np.random.default_rng(seed)
    ret = r.normal(0.0004, 0.011, n)
    close = 10000 * np.exp(np.cumsum(ret))
    idx = pd.bdate_range("2012-01-02", periods=n)
    return pd.DataFrame({"open": close, "high": close * 1.004, "low": close * 0.996, "close": close, "ret": pd.Series(ret, idx).values}, index=idx)


# ---------------------------------------------------------------- 策略

def positions(df: pd.DataFrame, kind: str, n: int, ma_filter: bool = False, target_vol: float = 0.15) -> pd.Series:
    c, h, l = df["close"], df["high"], df["low"]
    if kind == "donchian":
        m = max(2, n // 2)
        up, dn = h.rolling(n).max().shift(1), l.rolling(m).min().shift(1)
        pos, cur = [], 0
        for ci, u, d in zip(c.values, up.values, dn.values):
            if cur == 0 and not np.isnan(u) and ci > u:
                cur = 1
            elif cur == 1 and not np.isnan(d) and ci < d:
                cur = 0
            pos.append(cur)
        pos = pd.Series(pos, index=df.index, dtype=float)
    elif kind == "ma":
        pos = (c > c.rolling(n).mean()).astype(float)
    elif kind == "darvas":
        k = n
        hv, lv, cv = h.values, l.values, c.values
        pos, cur, top, bot, stop = [], 0, np.nan, np.nan, np.nan
        for i in range(len(cv)):
            if i >= k:
                # 箱頂：最近 k 天的最高價都沒超過 i-k 那天的最高價（它是這一段的新高）；箱底：箱頂之後的最低價
                if hv[i - k] >= hv[i - k + 1:i + 1].max() and hv[i - k] >= hv[max(0, i - k - 20):i - k + 1].max():
                    top = hv[i - k]
                    bot = lv[i - k:i + 1].min()
                    if cur == 1 and not np.isnan(bot):
                        stop = max(stop, bot * 0.995) if not np.isnan(stop) else bot * 0.995        # 新箱子：停損上移（只上不下）
            if cur == 0 and not np.isnan(top) and cv[i] > top and not np.isnan(bot):
                cur, stop = 1, bot * 0.995
            elif cur == 1 and not np.isnan(stop) and cv[i] < stop:
                cur, top, bot, stop = 0, np.nan, np.nan, np.nan
            pos.append(cur)
        pos = pd.Series(pos, index=df.index, dtype=float)
    elif kind in ("ensemble", "ensemble_vt"):
        # 事先固定、不調參：唐奇安 20／55／100 三個持有狀態平均（0～1）；_vt 再乘「目標波動度／近期波動度」（上限 1 倍）
        pos = sum(positions(df, "donchian", k) for k in (20, 55, 100)) / 3
        if kind == "ensemble_vt":
            vol = df["ret"].rolling(20).std() * np.sqrt(252)
            pos = pos * (target_vol / vol).clip(upper=1.0).fillna(0.0)
    elif kind == "tsmom":
        sig = (c.pct_change(n) > 0).astype(float)
        vol = df["ret"].rolling(20).std() * np.sqrt(252)
        pos = (sig * (target_vol / vol).clip(upper=1.0)).fillna(0.0)
    else:
        raise ValueError(kind)
    if ma_filter and kind != "ma":
        pos = pos * (c > c.rolling(200).mean()).astype(float)
    return pos.fillna(0.0)


def run(df: pd.DataFrame, pos: pd.Series) -> pd.Series:
    held = pos.shift(1).fillna(0.0)                                   # 今天收盤才知道訊號，明天才持有
    cost = pos.diff().abs().fillna(0.0).shift(1).fillna(0.0) * (COST_PTS_PER_SIDE / df["close"].shift(1))
    return held * df["ret"] - cost


def metrics(r: pd.Series) -> dict:
    if len(r) < 50:
        return {}
    eq = (1 + r).cumprod()
    years = len(r) / 252
    dd = (eq / eq.cummax() - 1).min()
    cagr = eq.iloc[-1] ** (1 / years) - 1
    sd = r.std() * np.sqrt(252)
    return {"cagr": cagr, "mdd": dd, "sharpe": (r.mean() * 252) / sd if sd else 0.0, "calmar": cagr / abs(dd) if dd else 0.0,
            "in_mkt": float((r != 0).mean()), "total": eq.iloc[-1] - 1}


def fmt(m: dict) -> str:
    return (f"年化 {m['cagr']:+.1%}｜最大回落 {m['mdd']:.1%}｜夏普 {m['sharpe']:.2f}｜Calmar {m['calmar']:.2f}｜持有時間 {m['in_mkt']:.0%}｜累計 {m['total']:+.0%}" if m else "資料太少")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--taifex-csv", nargs="*")
    ap.add_argument("--daily-csv")
    ap.add_argument("--synthetic", action="store_true")
    a = ap.parse_args(argv)
    if a.taifex_csv:
        df = read_taifex_csv(a.taifex_csv)
    elif a.daily_csv:
        df = read_daily_csv(a.daily_csv)
    elif a.synthetic:
        df = synthetic()
    else:
        ap.error("要給資料：--taifex-csv、--daily-csv 或 --synthetic")
    print(f"資料：{df.index[0]:%Y-%m-%d} ～ {df.index[-1]:%Y-%m-%d}，{len(df)} 個交易日（約 {len(df) / 252:.1f} 年）")
    cut = int(len(df) * 0.6)
    train, test = df.iloc[:cut], df.iloc[cut:]
    print(f"樣本內（選參數）：{train.index[0]:%Y-%m-%d} ～ {train.index[-1]:%Y-%m-%d}；樣本外（只看結果）：{test.index[0]:%Y-%m-%d} ～ {test.index[-1]:%Y-%m-%d}\n")
    bh = df["ret"]
    print("買進持有（全期）：", fmt(metrics(bh)))
    print("買進持有（樣本外）：", fmt(metrics(bh.iloc[cut:])), "\n")
    grid = [("donchian", n, f) for n in (20, 55, 100) for f in (False, True)] + [("ma", n, False) for n in (50, 100, 200)] + [("tsmom", n, f) for n in (60, 120, 250) for f in (False, True)] + [("darvas", k, f) for k in (3, 5) for f in (False, True)] + [("ensemble", 0, False), ("ensemble_vt", 0, False)]
    table = []
    for kind, n, f in grid:
        r = run(df, positions(df, kind, n, f))
        table.append((kind, n, f, metrics(r.iloc[:cut]), metrics(r.iloc[cut:]), metrics(r)))
    print("參數表（樣本內 Calmar → 樣本外年化／最大回落）：")
    for kind, n, f, mi, mo, _ in table:
        print(f"  {kind:8s} N={n:<4d} 均線過濾={'是' if f else '否'}  樣本內 {mi.get('calmar', 0):5.2f}  →  樣本外 年化 {mo.get('cagr', 0):+6.1%}  回落 {mo.get('mdd', 0):6.1%}  Calmar {mo.get('calmar', 0):5.2f}")
    best = max(table, key=lambda t: t[3].get("calmar", -9))
    print(f"\n樣本內選出：{best[0]} N={best[1]} 均線過濾={'是' if best[2] else '否'}")
    print("  樣本內：", fmt(best[3]))
    print("  樣本外：", fmt(best[4]))
    print("\n提醒：樣本外只有一段、年數有限；參數表看附近的參數是不是差不多，只有單一參數好看就是雜訊。成本設定為單邊 %.0f 指數點。" % COST_PTS_PER_SIDE)


if __name__ == "__main__":
    sys.exit(main())
