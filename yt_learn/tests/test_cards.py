import copy

from yt_learn import cards, families

EXAMPLE = {
    "id": "yt-7RZ9Ctot5No-orb15",
    "origin": "video",
    "title": "開盤 15 分鐘區間突破順勢（範例格式，非真實影片內容）",
    "video": {"id": "7RZ9Ctot5No", "title": "範例", "channel": "範例"},
    "claim": "影片說：開盤 15 分鐘的高低點當區間，突破就順勢進場，停損設 30 點。",
    "claimed_edge": "",
    "quotes": [{"t": 754, "text": "我們看開盤十五分鐘的高低點，突破就跟進，停損三十點"}],
    "testable": True,
    "why_not_testable": "",
    "rule": {"family": "orb", "params": {"range_min": 15}, "exits": {"bar_min": 5, "stop_pct": 0.15}, "session": "day"},
    "translation_notes": "影片講 30 點是在指數約 20,000 時；樣本期間指數約 40,000，換成 0.15%。",
    "frozen_at": "2026-12-26",
    "status": "idea",
    "notes": "",
}


def test_example_card_is_valid():
    assert cards.validate_card(EXAMPLE) == []
    assert cards.card_rule(EXAMPLE)["family"] == "orb"


def test_validation_messages():
    c = copy.deepcopy(EXAMPLE)
    c["id"] = "X"
    c["video"]["id"] = "short"
    c["quotes"] = []
    c["rule"]["family"] = "nope"
    c["frozen_at"] = "12/26"
    e = " | ".join(cards.validate_card(c))
    assert "id：" in e and "video.id" in e and "quotes" in e and "family" in e and "frozen_at" in e
    c2 = copy.deepcopy(EXAMPLE)
    c2["translation_notes"] = ""
    assert any("translation_notes" in x for x in cards.validate_card(c2))
    c3 = copy.deepcopy(EXAMPLE)
    c3["testable"], c3["why_not_testable"] = False, ""
    assert any("why_not_testable" in x for x in cards.validate_card(c3))
    c3["why_not_testable"] = "沒有選擇權報價資料"
    assert cards.validate_card(c3) == []
    assert cards.validate_card([]) == ["整張卡必須是 JSON 物件"]


def test_baseline_cards_in_repo_are_valid():
    from pathlib import Path
    base = Path(__file__).resolve().parents[1] / "baseline"
    loaded = cards.load_cards(base)
    assert len(loaded) >= 10
    for path, card in loaded:
        assert cards.validate_card(card) == [], path.name
        assert card["rule"]["family"] in families.FAMILIES
