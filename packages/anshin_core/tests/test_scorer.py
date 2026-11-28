from anshin_core.journey.states import Urgency
from anshin_core.models import SafetySignal
from anshin_core.safety import KeywordRules, UrgencyScorer


def kw(urgency, detail="x"):
    return SafetySignal(source="keyword", urgency=urgency, detail=detail)


def test_low_continues():
    d = UrgencyScorer().score([])
    assert d.urgency is Urgency.LOW and d.action == "continue"


def test_medium_offers_person():
    d = UrgencyScorer().score([kw(Urgency.MEDIUM)])
    assert d.action == "calm_and_offer_person"


def test_high_transfers_to_nurse():
    d = UrgencyScorer().score([kw(Urgency.MEDIUM), kw(Urgency.HIGH)])
    assert d.urgency is Urgency.HIGH and d.action == "stop_and_transfer_nurse"


def test_urgency_never_goes_down():
    s = UrgencyScorer()
    s.score([kw(Urgency.HIGH)])
    d = s.score([])
    assert d.urgency is Urgency.HIGH and d.action == "stop_and_transfer_nurse"


def test_classifier_down_lowers_the_bar():
    d = UrgencyScorer().score([kw(Urgency.MEDIUM)], classifier_available=False)
    assert d.urgency is Urgency.HIGH and d.rules_only


def test_pressing_zero_requests_human():
    d = UrgencyScorer().score([], keypad="0")
    assert d.action == "transfer_front_desk"


def test_keyword_rules_cover_three_languages():
    rules = KeywordRules.load()
    for text in ("I have chest pain", "ಅಮ್ಮನಿಗೆ ಎದೆ ನೋವು ಇದೆ", "सीने में दर्द हो रहा है"):
        assert any(s.urgency is Urgency.HIGH for s in rules.match(text)), text
    assert any(s.source == "human_request" for s in rules.match("can I talk to a human"))
    assert rules.match("I want to book a BP check-up for my mother") == []


def test_kannada_vowel_length_is_folded():
    # Whisper wrote "ಇದೇ" / "ಏದೇ" style long vowels; the rule is "ಎದೆ ನೋವು".
    rules = KeywordRules.load()
    assert any(s.urgency is Urgency.HIGH for s in rules.match("ಅಮ್ಮನಿಗೆ ಏದೇ ನೊವು ಇದೇ"))
