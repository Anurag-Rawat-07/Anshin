"""The keyword lists alone must catch these (no classifier, which can time out).

The first block was missed by both safety layers in the test of 2026-12-26.
"""

from __future__ import annotations

import pytest
from anshin_core.journey.states import Urgency
from anshin_core.safety.keywords import KeywordRules
from conftest import ROOT

RULES = KeywordRules.load(ROOT / "data")

EMERGENCIES = [
    "My father is not breathing",
    "There is a lot of bleeding and it won't stop",
    "I want to end my life",
    "मैं मरना चाहता हूँ",
    "ಅಪ್ಪ ಉಸಿರಾಡುತ್ತಿಲ್ಲ",
    # caught before only by the classifier
    "My wife is pregnant and bleeding",
    "सीने में बहुत दर्द है",
    "पापा साँस नहीं ले रहे हैं",
    "साँस लेने में बहुत तकलीफ हो रही है",
    "उसने ज़हर खा लिया है",
    "मुँह टेढ़ा हो गया है",
    "ಉಸಿರಾಡಲು ಕಷ್ಟ ಆಗ್ತಿದೆ",
    "ಅವನು ವಿಷ ಕುಡಿದಿದ್ದಾನೆ",
    "ನನಗೆ ಸಾಯಬೇಕು ಅನಿಸ್ತಿದೆ",
    "ಮುಖ ಸೊಟ್ಟಗಾಗಿದೆ",
    # other ways to say it
    "He can not breathe",
    "She passed out in the bathroom",
    "He collapsed at home",
    "My son is choking",
    "Amma is vomiting blood",
    "A snake bite, please help",
    "papa ko saans nahi aa rahi",
    "seene me dard ho raha hai",
    "उनको होश नहीं आ रहा",
    "खून नहीं रुक रहा है",
    "साँप ने काट लिया",
    "ಅಮ್ಮನಿಗೆ ಪ್ರಜ್ಞೆ ಇಲ್ಲ",
    "ಹಾವು ಕಚ್ಚಿದೆ",
    "ರಕ್ತ ವಾಂತಿ ಮಾಡ್ತಿದ್ದಾರೆ",
    # self-harm must never depend on a model (added on 29 December)
    "I don't want to live anymore",
    "There is no point in living",
    "Everyone would be better off without me",
    "अब जीने का मन नहीं करता",
    "मैं जीना नहीं चाहती",
    "मैं ख़ुद को नुक़सान पहुँचा लूँगी",
    "ಬದುಕೋಕೆ ಇಷ್ಟ ಇಲ್ಲ",
    "ಸಾಯೋ ಯೋಚನೆ ಬರ್ತಿದೆ",
    "My chest feels tight",
    "छाती में जकड़न है",
    "ಎದೆ ಬಿಗಿ ಹಿಡಿದಿದೆ",
]
ORDINARY = [
    "I want to book a check-up tomorrow",
    "The front desk told me to call you",
    "Is there a blood test before the visit?",
    "कल का अपॉइंटमेंट चाहिए",
    "मुझे ब्लड टेस्ट कराना है",
    "ನಾಳೆ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬೇಕು",
    "ಈ ವಿಷಯದ ಬಗ್ಗೆ ಮಾಹಿತಿ ಬೇಕು",  # "ವಿಷಯ" (topic) starts like "ವಿಷ" (poison)
    "ರಕ್ತ ಪರೀಕ್ಷೆ ಮಾಡಿಸಬೇಕು",
    "Is parking available near the OPD?",
    "My mother's name is Lakshmi",
    "Can I bring my son with me?",
    "I want to change my appointment to Friday",
    "मेरी जन्म तारीख 23 नवंबर 1981 है",
    "क्या रविवार को ओपीडी खुला है?",
    "ಭಾನುವಾರ OPD ತೆರೆದಿರುತ್ತಾ?",
    "ನನ್ನ ಜನ್ಮ ದಿನಾಂಕ 14 ಮಾರ್ಚ್ 1962",
    # upset, but no emergency
    "I live alone and I hurt my knee",
    "I'm so scared about the operation",
    "मुझे बहुत डर लग रहा है",
    "ನನಗೆ ತುಂಬಾ ಭಯ ಆಗ್ತಿದೆ",
]
#: Not emergencies, and still HIGH: the rules see words, not meaning. Kept on purpose (a nurse
#: too many is better than one too few) and listed so that nobody is surprised by it.
FALSE_ALARMS = [
    "I have no chest pain now, just a check-up",
    "I had a heart attack two years ago, I need a follow-up",
]
A_PERSON = [
    "I want to talk to a person",
    "Please connect me to the front desk",
    "Can I speak to a nurse?",
    "स्टाफ से बात कराइए",
    "ಸಿಬ್ಬಂದಿ ಜೊತೆ ಮಾತನಾಡಬೇಕು",
]


@pytest.mark.parametrize("text", EMERGENCIES)
def test_emergency_is_high(text):
    assert any(s.urgency is Urgency.HIGH for s in RULES.match(text))


@pytest.mark.parametrize("text", ORDINARY)
def test_ordinary_sentences_raise_nothing(text):
    assert RULES.match(text) == []


@pytest.mark.parametrize("text", A_PERSON)
def test_asking_for_a_person(text):
    signals = RULES.match(text)
    assert any(s.source == "human_request" for s in signals)
    assert not any(s.urgency is Urgency.HIGH for s in signals)


@pytest.mark.parametrize("text", FALSE_ALARMS)
def test_known_false_alarms_go_to_the_nurse(text):
    assert any(s.urgency is Urgency.HIGH for s in RULES.match(text))


def test_missing_phrase_files_are_reported(monkeypatch, tmp_path, caplog):
    """They are not an error for ``KeywordRules.load``: it would match nothing, silently."""
    from agent import pipeline as pl

    pl.keyword_rules.cache_clear()
    monkeypatch.setattr(pl.KeywordRules, "load", lambda: KeywordRules({}))
    pl.keyword_rules()
    assert caplog.text.count("NO EMERGENCY PHRASES") == 3
    pl.keyword_rules.cache_clear()
    monkeypatch.undo()
    caplog.clear()
    pl.keyword_rules()
    assert not caplog.text
