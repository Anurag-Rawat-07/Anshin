"""What may be said, sentence by sentence (no call, no network)."""

from __future__ import annotations

import pytest
from agent.line_cache import LineCache, fixed_lines
from agent.lines import LINES, ONE_MOMENT
from agent.replies import (
    ReplyTidy,
    claims_booking,
    claims_staff_joined,
    only_filler,
    plain,
    speakable,
    tidy_history,
    vary_one_moment,
)
from anshin_core.config import Settings
from anshin_core.llm import LLMMessage
from anshin_core.prompts import load_holding_line
from anshin_core.safety.output_filter import filter_sentence
from anshin_core.speech.tts_base import AudioChunk

CLAIMS = [
    "I've booked it for Monday at 10:30.",
    "I have booked your appointment.",
    "Done, it's booked for 10:30.",
    "Your appointment is booked with Dr. Rao.",
    "Your booking is confirmed.",
    "Booked for tomorrow at 11.",
    "I’ve moved your appointment to Friday.",
    # as Gemini really wrote them on 2026-12-26
    "ಸೋಮವಾರ 28 ಡಿಸೆಂಬರ್ ಬೆಳಿಗ್ಗೆ 10:00 ಗಂಟೆಗೆ ಅಪಾಯಿಂಟ್ಮೆಂಟ್ ಬುಕ್ ಆಗಿದೆ.",
    "बुधवार 30 दिसंबर, सुबह 9 बजे अपॉइंटमेंट बुक कर दिया है।",
    "मंगलवार सुबह 9 बजे का अपॉइंटमेंट दोबारा पक्का कर दिया है।",
    # ... and in the scripted calls of 2026-12-27
    "मैंने आपका अपॉइंटमेंट गुरुवार 31 दिसंबर को सुबह 8:30 बजे के लिए बदल दिया है।",
    "Meera Iyer के साथ बदल दिया है।",
    "ಅನನ್ಯ ರಾವ್ ಅವರ ಹತ್ತಿರ ಬುಕ್ ಮಾಡಲಾಗಿದೆ.",
    "ನಿಮ್ಮ ಸಮಯ ಬದಲಾಯಿಸಲಾಗಿದೆ.",
    "ಮಂಗಳವಾರ 10:00ಕ್ಕೆ ಅಪಾಯಿಂಟ್ಮೆಂಟ್ ನಿಗದಿಯಾಗಿದೆ.",
    "Your appointment has been changed to Friday.",
    # from the language prompts
    "ಆಯ್ತು, 10:30ಕ್ಕೆ ಬುಕ್ ಮಾಡಿದ್ದೀನಿ.",
    "हो गया, 10:30 बजे का अपॉइंटमेंट बुक कर दिया है।",
    "आपका अपॉइंटमेंट बुक हो गया है।",
    "ನಿಮ್ಮ ಸಮಯ ಬದಲಾಯಿಸಿದ್ದೇನೆ.",
]
NOT_CLAIMS = [
    "Shall I book it for 10:30?",
    "Would you like it booked with Dr. Rao?",
    "I can book that for you.",
    "It is not booked yet.",
    "Once it is booked, you will get a message.",
    "That time is already booked, but 11 is free.",
    "Your details are confirmed.",
    "Our OPD is open from 8 am to 2 pm.",
    "क्या मैं इसे बुक कर दूँ?",
    "अभी बुक नहीं हुआ है।",
    "ಬುಕ್ ಮಾಡಲಾ?",
    "ಇನ್ನೂ ಬುಕ್ ಮಾಡಲಾಗಿಲ್ಲ.",
    "ಅಪಾಯಿಂಟ್ಮೆಂಟ್ ಬುಕ್ ಮಾಡೋಣ.",
    "मैंने भाषा बदल दी है।",
    "क्या समय बदल दिया जाए?",
    "समय फ्रंट डेस्क से बदल दिया जाएगा।",
    "वे आपको फोन करके यह पक्का कर देंगे।",
    "The appointment can be changed at the front desk.",
    "ಇನ್ನೂ ಬುಕ್ ಆಗಿಲ್ಲ.",
    "ಬುಕ್ ಮಾಡುತ್ತಿದ್ದೇನೆ, ಒಂದು ನಿಮಿಷ.",
]


@pytest.mark.parametrize("text", CLAIMS)
def test_booking_claims_are_seen(text):
    assert claims_booking(text)


@pytest.mark.parametrize("text", NOT_CLAIMS)
def test_other_sentences_are_not_claims(text):
    assert claims_booking(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "The nurse has joined the call.",
        "You are now connected to the duty nurse.",
        "Our nurse is on the line.",
        "नर्स लाइन पर हैं।",
        "ನರ್ಸ್ ಕರೆಗೆ ಸೇರಿದ್ದಾರೆ.",
    ],
)
def test_staff_joined_claims(text):
    assert claims_staff_joined(text)


@pytest.mark.parametrize("lang", ["en", "kn", "hi"])
def test_our_own_lines_pass_every_check(lang):
    """None of the fixed lines claims a booking, a nurse on the line, or a medical fact."""
    for text in fixed_lines():
        assert not claims_booking(text) and not claims_staff_joined(text), text
        assert filter_sentence(text, lang=lang).allowed, text
    assert len(ONE_MOMENT[lang]) > 1 and all(lang in texts for texts in LINES.values())


@pytest.mark.parametrize(
    ("written", "spoken"),
    [
        ("**Monday**, 10:30 morning", "Monday, 10:30 morning"),
        ("- Dr. Rao at 11", "Dr. Rao at 11"),
        ("1. Monday", "Monday"),
        ("We are open 8 am - 2 pm.", "We are open 8 am - 2 pm."),
        ("Your token is 12. ", "Your token is 12."),
        ("See [the map](https://x.in) 🙂", "See the map"),
        ("ನಾಳೆ ಬೆಳಿಗ್ಗೆ 10:30ಕ್ಕೆ", "ನಾಳೆ ಬೆಳಿಗ್ಗೆ 10:30ಕ್ಕೆ"),
    ],
)
def test_markdown_is_not_read_out(written, spoken):
    assert speakable(written) == spoken


def test_no_second_greeting_and_nothing_twice():
    tidy = ReplyTidy(greeted=True, notice_given=True)
    assert tidy("Hello.") == "" and tidy.held == "Hello."
    assert tidy("This call is recorded to help with your booking.") == ""
    assert tidy("Who is it for?") == "Who is it for?"
    assert tidy("Who is it for?") == ""
    assert tidy("ನಮಸ್ಕಾರ.") == "ನಮಸ್ಕಾರ."  # at the end it is a goodbye


def test_the_recording_notice_is_given_once():
    notice = "This call is recorded to help with your booking."
    assert ReplyTidy(greeted=True, notice_given=False)(notice) == notice


def test_fillers():
    assert only_filler("Hmm.") and only_filler("um, uh")
    for answer in ("yes", "ok", "no", "ಹೂಂ", "हाँ", "10"):
        assert not only_filler(answer)
    assert plain("I can’t breathe") == "I can't breathe"


def test_one_moment_is_varied_and_other_lines_are_not():
    line = load_holding_line("one_moment", "en")
    assert len({vary_one_moment(line, "en", n) for n in range(3)}) == 3
    booking = load_holding_line("booking", "en")
    assert vary_one_moment(booking, "en", 1) == booking


def _calls(*ids):
    return [
        {"id": i, "type": "function", "function": {"name": "book_slot", "arguments": "{}"}}
        for i in ids
    ]


def test_history_keeps_tool_results_next_to_their_call():
    user = LLMMessage(role="user", content="chest pain")
    late = LLMMessage(role="tool", tool_call_id="a", name="book_slot", content="{}")
    asked = LLMMessage(role="assistant", content="", tool_calls=_calls("a", "b"))
    history = [asked, user, late]
    tidy_history(history)
    assert [m.role for m in history] == ["assistant", "tool", "tool", "user"]
    assert history[1] is late and "not finished" in history[2].content
    same = list(history)
    tidy_history(history)
    assert history == same  # nothing to do the second time


def test_history_with_the_same_id_twice():
    """Some providers number the calls of every round from 0."""
    rounds = []
    for n in "12":
        rounds.append(LLMMessage(role="assistant", content="", tool_calls=_calls("call_0")))
        rounds.append(LLMMessage(role="tool", tool_call_id="call_0", name="x", content=n))
    history = list(rounds)
    tidy_history(history)
    assert history == rounds


# ------------------------------------------------------------------------- lines on disk
def test_only_fixed_lines_are_stored(tmp_path):
    cache = LineCache(Settings(_env_file=None), tmp_path)
    audio = [AudioChunk(pcm=b"\1\0" * 10, sample_rate=cache.rate)]
    greeting = load_holding_line("greeting", "en").strip()
    cache.save("Hello Lakshmi, your appointment is on Monday.", "en", "normal", audio)
    assert not list(tmp_path.iterdir())
    cache.save(greeting, "en", "normal", audio)
    (chunk,) = cache.load(greeting, "en", "normal")
    assert chunk.pcm == audio[0].pcm
    assert cache.load(greeting, "en", "calm") is None  # another speed


def test_another_voice_is_another_file(tmp_path):
    a = LineCache(Settings(_env_file=None, sarvam_tts_speaker="one"), tmp_path)
    b = LineCache(Settings(_env_file=None, sarvam_tts_speaker="two"), tmp_path)
    greeting = load_holding_line("greeting", "en").strip()
    a.save(greeting, "en", "normal", [AudioChunk(pcm=b"\1\0", sample_rate=a.rate)])
    assert a.load(greeting, "en", "normal") and b.load(greeting, "en", "normal") is None


def test_a_broken_folder_is_only_a_slower_call(tmp_path):
    blocked = tmp_path / "file"
    blocked.write_text("")
    cache = LineCache(Settings(_env_file=None), blocked)
    greeting = load_holding_line("greeting", "en").strip()
    cache.save(greeting, "en", "normal", [AudioChunk(pcm=b"\1\0", sample_rate=cache.rate)])
    assert cache.load(greeting, "en", "normal") is None
