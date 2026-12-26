from yt_learn import mine


def segs(*lines):
    return [{"s": float(i * 10), "d": 10.0, "t": t} for i, t in enumerate(lines)]


def test_cn_to_number():
    cases = {"十五": 15, "三十": 30, "二百五十": 250, "一千二": 1200, "兩萬三": 23000, "一萬五千": 15000, "十": 10,
             "20": 20, "2.5": 2.5, "一百": 100, "二十五": 25, "零": 0}
    for s, v in cases.items():
        assert mine.cn_to_number(s) == v, (s, mine.cn_to_number(s))
    assert mine.cn_to_number("") is None and mine.cn_to_number("abc") is None


def test_count_terms_word_boundaries():
    t = mine.count_terms("今天看 MA 和 MACD，停損設好，MARKET 不算。突破之後突破失敗，IV 很高，CALL 賣方。")
    assert t["指標"]["MA"] == 1 and t["指標"]["MACD"] == 1
    assert t["進出場"]["突破"] == 2 and t["進出場"]["停損"] == 1
    assert t["選擇權"]["IV"] == 1 and t["選擇權"]["CALL"] == 1 and t["選擇權"]["賣方"] == 1


def test_param_hints_stop_ma_rsi_and_split_across_segments():
    s = segs("我的停損設三十", "點，停利拉到一百點", "用 20 日均線過濾，RSI 14 低於 30", "口數不要超過三口")
    h = {(x["kw"], x["num"], x["unit"]) for x in mine.param_hints(s)}
    assert ("停損", 30, "點") in h
    assert ("停利", 100, "點") in h
    assert ("均線", 20, "日均") in h or ("均線", 20, "指標參數") in h
    assert ("RSI", 14, "指標參數") in h
    assert ("口數", 3, "口") in h


def test_hints_ignore_numbers_without_keywords():
    s = segs("今天是二十五號，天氣很好，我吃了三顆蘋果")
    assert mine.param_hints(s) == []


def test_mine_transcript_shape():
    rec = {"id": "abc", "title": "t", "segments": segs("開盤區間突破，停損三十點", "夜盤也可以做")}
    r = mine.mine_transcript(rec)
    assert r["terms"]["時間"]["夜盤"] == 1 and r["first_at"]["突破"] == 0.0
    assert any(h["kw"] == "停損" and h["num"] == 30 for h in r["hints"])
