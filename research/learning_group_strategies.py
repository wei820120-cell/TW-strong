"""學習組（knowledge/methods 的筆記）→ 日 K 可驗證的規則 → 回測（只研究，不下單）。

來源與我的解讀（事先寫死，總共 5 個變體，不事後加）
- 巨人傑（動態槓桿）：「行情不好、開始賠錢時快速降」「兩個時點才重新嘗試加：開盤全面跌停覺得機會來了／大盤明顯回穩」「看對了、未實現獲利拉開才慢慢加」。
    D0  買進持有（比較用）
    D1  只降不加：距 60 日高點回落 <5% 持 100%；5%～10% 持 50%；≥10% 持 0%
    D2  D1 ＋ 抄底試單：危機中（回落≥10%）出現單日跌幅 ≥4% → 隔日起 25% 部位持有 10 天
    D3  D1 ＋ 回穩加碼：危機中收盤站上 20 日均線 → 50% 部位（回到 20 日均線之下就回 0%）
    D4  D1 ＋ D2 ＋ D3
- pingyunhuang 的日內突破（今日高點買、低點空）：日 K 只剩「簡單版」，已在前一輪驗證（無優勢）；日內版就是現有策略 A／A1，只有 36 天分 K 資料，見 TW-strong 回測台。
- 另做「恐慌日之後」事件研究（不是策略）：單日跌 ≥3／4／5% 之後 1／5／10 日報酬，以及量能放大（相對 20 日均量）的影響。

報酬一律用「報酬率」（1 倍曝險＝100% 部位），所以微台、小台、大台相同；換算口數看輸出最後一段。
訊號用當天收盤，隔天才持有；調整部位成本：每變動 100% 部位付單邊 3 指數點。
"""
from __future__ import annotations

import sys

import numpy as np
import pandas as pd

COST_PTS = 3.0


def load(path: str) -> pd.DataFrame:
    return pd.read_csv(path, index_col=0, parse_dates=True)


def pos_dynamic(df: pd.DataFrame, panic: bool, stable: bool) -> pd.Series:
    c, ret = df["close"], df["ret"]
    dd = c / c.rolling(60, min_periods=20).max() - 1
    ma20 = c.rolling(20).mean()
    pos = pd.Series(0.0, index=df.index)
    probe_left = 0
    for i, d in enumerate(df.index):
        x = dd.iloc[i]
        if np.isnan(x):
            continue
        if x > -0.05:
            p = 1.0
        elif x > -0.10:
            p = 0.5
        else:
            p = 0.0
            if stable and c.iloc[i] > ma20.iloc[i]:
                p = 0.5
            if panic:
                if ret.iloc[i] <= -0.04:
                    probe_left = 10
                if probe_left > 0:
                    p = max(p, 0.25)
        if probe_left > 0:
            probe_left -= 1
        pos.iloc[i] = p
    return pos


def run(df: pd.DataFrame, pos: pd.Series) -> pd.Series:
    held = pos.shift(1).fillna(0.0)
    cost = pos.diff().abs().fillna(0.0).shift(1).fillna(0.0) * (COST_PTS / df["close"].shift(1))
    return held * df["ret"] - cost


def metrics(r: pd.Series) -> dict:
    eq = (1 + r).cumprod()
    yrs = len(r) / 252
    dd = (eq / eq.cummax() - 1).min()
    cagr = eq.iloc[-1] ** (1 / yrs) - 1
    sd = r.std() * np.sqrt(252)
    return {"cagr": cagr, "mdd": dd, "sharpe": r.mean() * 252 / sd if sd else 0, "calmar": cagr / abs(dd) if dd else 0, "total": eq.iloc[-1] - 1}


def fmt(m: dict) -> str:
    return f"年化 {m['cagr']:+.1%}｜最大回落 {m['mdd']:.1%}｜夏普 {m['sharpe']:.2f}｜Calmar {m['calmar']:.2f}｜累計 {m['total']:+.0%}"


def event_study(df: pd.DataFrame) -> None:
    c = df["close"]
    base = {h: (c.shift(-h) / c - 1) for h in (1, 5, 10)}
    print("無條件（所有交易日）平均報酬：", "  ".join(f"{h}日 {base[h].mean():+.2%}" for h in base), f"（樣本 {len(df)}）\n")
    vr = df["volume"] / df["volume"].rolling(20).median().shift(1)
    for thr in (-0.03, -0.04, -0.05):
        ev = df["ret"] <= thr
        n = int(ev.sum())
        line = f"單日跌 ≤{thr:.0%}（{n} 天）：" + "  ".join(f"{h}日後 平均 {base[h][ev].mean():+.2%} 上漲比例 {(base[h][ev] > 0).mean():.0%}" for h in base)
        print(line)
    ev = df["ret"] <= -0.03
    for name, m in (("量能放大≥1.3 倍", vr >= 1.3), ("量能未放大<1.3 倍", vr < 1.3)):
        e = ev & m
        print(f"  跌 ≤3% 且{name}（{int(e.sum())} 天）：" + "  ".join(f"{h}日後 {base[h][e].mean():+.2%}" for h in base))
    # 深度回落後
    dd = c / c.rolling(120, min_periods=60).max() - 1
    for thr in (-0.10, -0.15):
        e = (dd <= thr) & (dd.shift(1) > thr)       # 剛跌破這條線的那一天
        print(f"距 120 日高點回落首次達 {thr:.0%}（{int(e.sum())} 次）：" + "  ".join(f"{h}日後 {base[h][e].mean():+.2%}" for h in base))
    yrs = df.index.year
    ev4 = df["ret"] <= -0.04
    print("\n單日跌 ≤4% 的日期：", ", ".join(f"{d:%Y-%m-%d}({r:.1%})" for d, r in df.loc[ev4, "ret"].items()))
    print("   隔日起 5 日報酬：", ", ".join(f"{v:+.1%}" for v in base[5][ev4].dropna().values))


def main(path: str = "tx_daily_2010_2025.csv") -> None:
    df = load(path)
    print(f"資料 {df.index[0]:%Y-%m-%d} ~ {df.index[-1]:%Y-%m-%d}，{len(df)} 天\n")
    S = {"D0 買進持有": pd.Series(1.0, index=df.index), "D1 只降不加": pos_dynamic(df, False, False), "D2 +抄底試單": pos_dynamic(df, True, False), "D3 +回穩加碼": pos_dynamic(df, False, True), "D4 全部": pos_dynamic(df, True, True)}
    rs = {k: run(df, p) for k, p in S.items()}
    for per, (a, b) in {"2010-2015": ("2010", "2015"), "2016-2025": ("2016", "2025"), "全期": ("2010", "2025")}.items():
        print(f"== {per}")
        for k, r in rs.items():
            print(f"  {k:12s}", fmt(metrics(r.loc[a:b])))
    Y = pd.DataFrame({k: r.groupby(r.index.year).apply(lambda x: (1 + x).prod() - 1) for k, r in rs.items()})
    print("\n逐年報酬(%)\n", (Y * 100).round(1).to_string())
    print("\n=== 恐慌日事件研究")
    event_study(df)
    last = df["close"].iloc[-1]
    for name, mult in (("大台", 200), ("小台", 50), ("微台", 10)):
        print(f"{name}：指數 {last:,.0f} 時 1 口名目 ≈ {last * mult / 1e4:,.1f} 萬元；資金 100 萬、100% 部位 ≈ {100e4 / (last * mult):.1f} 口")


if __name__ == "__main__":
    main(*sys.argv[1:])
