#!/usr/bin/env python3
"""volume_fetch.py 的單元測試（不連網）。pytest 或直接 python3 都能跑：python3 dashboard/dev/test_volume_fetch.py"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import volume_fetch as vf  # noqa: E402


def twse_rows(n=700, date="1151230", start=1101):
    rows = [{"Date": date, "Code": str(start + i), "Name": f"股{i}", "TradeVolume": str(1000 * (i + 1)), "TradeValue": str(10_000_000 * (i + 1))} for i in range(n)]
    return rows


def tpex_rows(n=450, date="1151230", start=3101):
    return [{"Date": date, "SecuritiesCompanyCode": str(start + i), "CompanyName": f"櫃{i}", "TradingShares": f"{2000 * (i + 1):,}", "TransactionAmount": f"{5_000_000 * (i + 1):,}"} for i in range(n)]


def fake_fetch(twse=None, tpex=None, fail=()):
    def f(url):
        if url == vf.TWSE_URL:
            if "twse" in fail:
                raise OSError("boom")
            return twse if twse is not None else twse_rows()
        if url == vf.TPEX_URL:
            if "tpex" in fail:
                raise OSError("boom")
            return tpex if tpex is not None else tpex_rows()
        raise AssertionError(url)
    return f


def test_parse_rows_units_and_filters():
    rows = [
        {"Code": "2330", "TradeVolume": "30,123,456", "TradeValue": "30,390,000,000"},      # 一般股，逗號
        {"Code": "2882A", "TradeVolume": "1500", "TradeValue": "75000"},                     # 特別股：1500 股＝1.5 張→2 張（四捨五入）
        {"Code": "00878", "TradeVolume": "50000000", "TradeValue": "1100000000"},            # ETF
        {"Code": "030001", "TradeVolume": "999999", "TradeValue": "1"},                      # 權證：不收
        {"Code": "12345", "TradeVolume": "1000", "TradeValue": "1"},                         # 5 碼非 ETF：不收
        {"Code": "1101", "TradeVolume": "--", "TradeValue": "--"},                           # 沒成交：略過
        {"Code": "2002", "TradeVolume": "4000", "TradeValue": "--"},                         # 金額缺：留 None
        {"證券代號": "2603", "成交股數": "7,000", "成交金額": "350,000"},                     # 中文欄位名
    ]
    out = vf.parse_rows(rows, ("Code", "證券代號"), ("TradeVolume", "成交股數"), ("TradeValue", "成交金額"))
    assert out["2330"] == [30123, 303.9]
    assert out["2882A"] == [2, 0.0]
    assert out["00878"] == [50000, 11.0]
    assert "030001" not in out and "12345" not in out and "1101" not in out
    assert out["2002"] == [4, None]
    assert out["2603"] == [7, 0.0]


def test_iso_date_formats():
    assert vf.iso_date([{"Date": "1151230"}]) == "2026-12-30"
    assert vf.iso_date([{"Date": "20261230"}]) == "2026-12-30"
    assert vf.iso_date([{"日期": "115/12/30"}]) == "2026-12-30"
    assert vf.iso_date([{"Date": "2026-12-30"}]) == "2026-12-30"
    assert vf.iso_date([{"Code": "2330"}]) is None
    assert vf.iso_date([]) is None


def test_collect_same_date_merges_both_markets():
    by_date, msgs = vf.collect(fake_fetch())
    assert list(by_date) == ["2026-12-30"]
    rows = by_date["2026-12-30"]
    assert len(rows) == 700 + 450
    assert rows["1101"] == [1, 0.1] and rows["3101"] == [2, 0.05]
    assert any("上市" in m for m in msgs) and any("上櫃" in m for m in msgs)


def test_collect_stale_otc_goes_to_its_own_date():
    by_date, _ = vf.collect(fake_fetch(tpex=tpex_rows(date="1151229")))
    assert sorted(by_date) == ["2026-12-29", "2026-12-30"]
    assert "3101" in by_date["2026-12-29"] and "3101" not in by_date["2026-12-30"]
    assert "1101" in by_date["2026-12-30"] and "1101" not in by_date["2026-12-29"]


def test_collect_drops_short_or_failed_markets():
    by_date, msgs = vf.collect(fake_fetch(tpex=tpex_rows(n=50)))          # 只有 50 檔：當成抓壞
    assert list(by_date) == ["2026-12-30"] and "3101" not in by_date["2026-12-30"]
    assert any("上櫃" in m and "抓壞" in m for m in msgs)
    by_date, msgs = vf.collect(fake_fetch(fail=("twse", "tpex")))
    assert by_date == {} and len(msgs) == 2
    by_date, msgs = vf.collect(fake_fetch(twse={"error": "x"}))            # 格式不對
    assert list(by_date) == ["2026-12-30"] and any("格式" in m for m in msgs)


def test_collect_missing_date_borrows_or_refuses():
    no_date = [{k: v for k, v in r.items() if k != "Date"} for r in tpex_rows()]
    by_date, msgs = vf.collect(fake_fetch(tpex=no_date))
    assert list(by_date) == ["2026-12-30"] and "3101" in by_date["2026-12-30"]
    both = ([{k: v for k, v in r.items() if k != "Date"} for r in twse_rows()], no_date)
    by_date, msgs = vf.collect(fake_fetch(twse=both[0], tpex=both[1]))
    assert by_date == {}                                                    # 兩邊都沒日期：不猜今天


def test_write_day_merge_unchanged_and_format():
    with tempfile.TemporaryDirectory() as td:
        did, n = vf.write_day(td, "2026-12-30", {"2330": [3000, 30.39], "1101": [10, 0.5]})
        assert did and n == 2
        p = Path(td) / "2026-12-30.json"
        obj = json.loads(p.read_text(encoding="utf-8"))
        assert obj == {"date": "2026-12-30", "rows": {"1101": [10, 0.5], "2330": [3000, 30.39]}}
        text1 = p.read_text(encoding="utf-8")
        did, n = vf.write_day(td, "2026-12-30", {"2330": [3000, 30.39]})    # 沒變 → 不寫
        assert not did and n == 2 and p.read_text(encoding="utf-8") == text1
        did, n = vf.write_day(td, "2026-12-30", {"2330": [3100, 31.0], "6908": [7700, 10.32]})   # 合併：同代號用新的、舊的留著
        assert did and n == 3
        assert json.loads(p.read_text(encoding="utf-8"))["rows"] == {"1101": [10, 0.5], "2330": [3100, 31.0], "6908": [7700, 10.32]}
        did, n = vf.write_day(td, "2026-12-31", {"2330": [1, 0.0]}, dry=True)    # 試跑：回報有變但不寫檔
        assert did and not (Path(td) / "2026-12-31.json").exists()
        assert not list(Path(td).glob("*.tmp"))


def test_prune_keeps_newest():
    with tempfile.TemporaryDirectory() as td:
        for d in ("2026-12-26", "2026-12-28", "2026-12-29", "2026-12-30"):
            (Path(td) / f"{d}.json").write_text("{}", encoding="utf-8")
        (Path(td) / "notes.json").write_text("{}", encoding="utf-8")          # 不是日期檔：不碰
        gone = vf.prune(td, 2)
        assert gone == ["2026-12-26.json", "2026-12-28.json"]
        assert sorted(p.name for p in Path(td).glob("*.json")) == ["2026-12-29.json", "2026-12-30.json", "notes.json"]


def test_main_end_to_end_with_fake_network(monkeypatch=None):
    with tempfile.TemporaryDirectory() as td:
        orig = vf.get_json
        vf.get_json = fake_fetch()
        try:
            # main() 內部用 collect()（預設參數在定義時綁定 get_json），所以這裡直接測 collect＋write_day 的組合
            by_date, _ = vf.collect(vf.get_json)
            for d, rows in by_date.items():
                vf.write_day(td, d, rows)
        finally:
            vf.get_json = orig
        obj = json.loads((Path(td) / "2026-12-30.json").read_text(encoding="utf-8"))
        assert obj["date"] == "2026-12-30" and len(obj["rows"]) == 1150


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print("ok", fn.__name__)
    print(f"{len(fns)} passed")
