"""把這輪研究的證據組成一套「核心＋風控」策略，並用事先寫好的標準選出，不事後調參（只研究，不下單）。

證據（見 Market- 的 knowledge/methods/台指期長期策略研究-網路與學術資料整理.md）
- 台股 2010–2025 買進持有年化約 14%，但最大回落 −31%；趨勢跟隨、動態降槓桿都沒贏過報酬，價值在降回落。
- 波動會延續（今日振幅與前 5 日平均相關 0.5）→ 用「目標波動度」控制部位，波動大就自動縮小。
- 恐慌日（單日跌 ≥4%）之後 5 日平均 +3.4%（18 次，只能當線索）→ 只當小部位的附加項。
- 簡單日內突破 16 年沒有優勢 → 不放進核心。

候選（共 7 個，事先固定；訊號用當天收盤，部位 −1～+1.5 倍）
  B0 買進持有
  S1 只做波動度目標：部位 = min(1, 15%／近 20 日年化波動)
  S2 200 日均線之上才持有 × 波動度目標
  S3 三合一趨勢（唐奇安 20／55／100 平均）× 波動度目標
  S4 = S2 ＋ 恐慌補位：均線之下（空手）時，單日跌 ≥4% → 隔日起 5 天持 50%
  S5 = S4 ＋ 允許最多 1.5 倍（波動低時加碼）
  S6 多空：200 日均線之上做多、之下做空 × 波動度目標（上限 1 倍）

選擇標準（事先寫好）：候選必須①前段（2010–2017）與後段（2018–2025）都是正報酬；②全期最大回落 ≤ 買進持有的 2/3；③全期夏普 ≥ 買進持有。通過者取全期 Calmar 最高。
穩健性：另跑「隔日開盤成交」（不是收盤價成交）、成本 3／10／20 點。
"""
from __future__ import annotations

import sys

import numpy as np
import pandas as pd

COST = 3.0
TARGET_VOL = 0.15


def vol20(df):
    return df["ret"].rolling(20).std() * np.sqrt(252)


def donchian_hold(df, n):
    m = max(2, n // 2)
    up, dn = df["high"].rolling(n).max().shift(1), df["low"].rolling(m).min().shift(1)
    cur, out = 0, []
    for c, u, d in zip(df["close"].values, up.values, dn.values):
        if cur == 0 and not np.isnan(u) and c > u:
            cur = 1
        elif cur == 1 and not np.isnan(d) and c < d:
            cur = 0
        out.append(cur)
    return pd.Series(out, index=df.index, dtype=float)


def candidates(df: pd.DataFrame) -> dict[str, pd.Series]:
    c, ret = df["close"], df["ret"]
    v = vol20(df)
    scale = lambda cap: (TARGET_VOL / v).clip(upper=cap).fillna(0.0)          # noqa: E731
    above = (c > c.rolling(200).mean()).astype(float)
    trend3 = sum(donchian_hold(df, n) for n in (20, 55, 100)) / 3
    out = {"B0 買進持有": pd.Series(1.0, index=df.index), "S1 波動度目標": scale(1.0), "S2 200均線×波動度": above * scale(1.0), "S3 三合一×波動度": trend3 * scale(1.0)}

    def panic_overlay(base: pd.Series, flat_mask: pd.Series) -> pd.Series:
        pos, left = base.copy(), 0
        for i in range(len(df)):
            if flat_mask.iloc[i] and ret.iloc[i] <= -0.04:
                left = 5
            if left > 0:
                pos.iloc[i] = max(pos.iloc[i], 0.5)
                left -= 1
        return pos

    s2 = above * scale(1.0)
    out["S4 S2＋恐慌補位"] = panic_overlay(s2, above == 0)
    out["S5 S4＋最多1.5倍"] = panic_overlay(above * scale(1.5), above == 0)
    out["S6 多空×波動度"] = (above * 2 - 1) * scale(1.0)
    return out


def run_close(df, pos, cost=COST):
    """假設在訊號當天收盤成交（期貨收盤前幾分鐘可成交，約略成立）。"""
    held = pos.shift(1).fillna(0.0)
    c = pos.diff().abs().fillna(0.0).shift(1).fillna(0.0) * (cost / df["close"].shift(1))
    return held * df["ret"] - c


def run_open(df, pos, cost=COST):
    """較保守：訊號隔天開盤成交；隔夜缺口吃舊部位、日內吃新部位。"""
    intra = df["close"] / df["open"] - 1
    gap = (1 + df["ret"]) / (1 + intra) - 1
    old, new = pos.shift(2).fillna(0.0), pos.shift(1).fillna(0.0)
    c = (new - old).abs() * (cost / df["open"])
    return old * gap + new * intra - c


def metrics(r):
    eq = (1 + r).cumprod()
    yrs = len(r) / 252
    dd = (eq / eq.cummax() - 1).min()
    cagr = eq.iloc[-1] ** (1 / yrs) - 1
    sd = r.std() * np.sqrt(252)
    return {"cagr": cagr, "mdd": dd, "sharpe": r.mean() * 252 / sd if sd else 0, "calmar": cagr / abs(dd) if dd else 0, "total": eq.iloc[-1] - 1}


def fmt(m):
    return f"年化 {m['cagr']:+.1%}｜回落 {m['mdd']:.1%}｜夏普 {m['sharpe']:.2f}｜Calmar {m['calmar']:.2f}"


def main(path="tx_daily_2010_2025.csv"):
    df = pd.read_csv(path, index_col=0, parse_dates=True)
    cands = candidates(df)
    rc = {k: run_close(df, p) for k, p in cands.items()}
    ro = {k: run_open(df, p) for k, p in cands.items()}
    print(f"資料 {df.index[0]:%Y-%m-%d} ~ {df.index[-1]:%Y-%m-%d}，{len(df)} 天；候選 {len(cands)} 個\n")
    for per, (a, b) in {"前段 2010-2017": ("2010", "2017"), "後段 2018-2025": ("2018", "2025"), "全期": ("2010", "2025")}.items():
        print("==", per, "（收盤成交）")
        for k, r in rc.items():
            print(f"  {k:18s}", fmt(metrics(r.loc[a:b])))
    bh = metrics(rc["B0 買進持有"])
    print("\n== 依事先標準篩選（前後段皆正報酬、回落 ≤ 買進持有 2/3、夏普 ≥ 買進持有）")
    passed = []
    for k, r in rc.items():
        if k.startswith("B0"):
            continue
        m1, m2, mf = metrics(r.loc["2010":"2017"]), metrics(r.loc["2018":"2025"]), metrics(r)
        ok = m1["cagr"] > 0 and m2["cagr"] > 0 and abs(mf["mdd"]) <= abs(bh["mdd"]) * 2 / 3 and mf["sharpe"] >= bh["sharpe"]
        print(f"  {k:18s} 前段{m1['cagr']:+.1%} 後段{m2['cagr']:+.1%} 回落{mf['mdd']:.1%} 夏普{mf['sharpe']:.2f} → {'通過' if ok else '不通過'}")
        if ok:
            passed.append((mf["calmar"], k))
    best = max(passed)[1] if passed else None
    print("\n選出：", best or "沒有候選通過")
    if best:
        print("\n== 穩健性：", best)
        print("  收盤成交 ", fmt(metrics(rc[best])))
        print("  隔日開盤 ", fmt(metrics(ro[best])))
        for c in (10, 20):
            print(f"  成本{c}點 ", fmt(metrics(run_close(df, cands[best], c))))
        r = rc[best]
        Y = pd.DataFrame({"策略": r.groupby(r.index.year).apply(lambda x: (1 + x).prod() - 1), "買進持有": rc["B0 買進持有"].groupby(df.index.year).apply(lambda x: (1 + x).prod() - 1)})
        print("\n逐年(%)\n", (Y * 100).round(1).T.to_string())
        pos = cands[best]
        print("\n部位統計：平均 %.2f 倍，換部位天數 %d（%.1f 次/年），最近部位 %.2f（%s）" % (pos.mean(), int((pos.diff().abs() > 0.05).sum()), (pos.diff().abs() > 0.05).sum() / (len(pos) / 252), pos.iloc[-1], df.index[-1].date()))
    return cands, rc, ro


if __name__ == "__main__":
    main(*sys.argv[1:])
