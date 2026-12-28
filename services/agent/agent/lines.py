"""Fixed lines only the voice agent says (handoff waits, silence). OWNER: Role A.

The lines shared with the text channels are in ``anshin_core/prompts/holding_lines.yaml``.
None of these gives medical advice: what to tell a caller when no nurse joins an emergency
needs sign-off by the hospital, so they only say what staff have been told.
"""

from __future__ import annotations

LINES: dict[str, dict[str, str]] = {
    # nobody joined in time; staff have the case and the caller's number is on record
    "staff_will_call": {
        "en": "No one has been able to join yet. The hospital staff have been alerted and "
        "will call you back. You can also stay on the line.",
        "kn": "ಇನ್ನೂ ಯಾರೂ ಸೇರಲು ಆಗಿಲ್ಲ. ಆಸ್ಪತ್ರೆ ಸಿಬ್ಬಂದಿಗೆ ತಿಳಿಸಿದ್ದೇನೆ, ಅವರು ನಿಮಗೆ ಕರೆ "
        "ಮಾಡುತ್ತಾರೆ. ನೀವು ಲೈನ್‌ನಲ್ಲೇ ಇರಬಹುದು.",
        "hi": "अभी तक कोई जुड़ नहीं पाया है। अस्पताल के स्टाफ़ को बता दिया गया है, वे आपको कॉल "
        "करेंगे। आप लाइन पर भी रह सकते हैं।",
    },
    # the same, but the number is not on record: no promise of a call back
    "staff_stay_on_line": {
        "en": "No one has been able to join yet. The hospital staff have been alerted. "
        "Please stay on the line.",
        "kn": "ಇನ್ನೂ ಯಾರೂ ಸೇರಲು ಆಗಿಲ್ಲ. ಆಸ್ಪತ್ರೆ ಸಿಬ್ಬಂದಿಗೆ ತಿಳಿಸಿದ್ದೇನೆ. ದಯವಿಟ್ಟು "
        "ಲೈನ್‌ನಲ್ಲೇ ಇರಿ.",
        "hi": "अभी तक कोई जुड़ नहीं पाया है। अस्पताल के स्टाफ़ को बता दिया गया है। कृपया लाइन पर "
        "बने रहिए।",
    },
    # neither a case nor a ticket could be saved: never claim that staff know
    "staff_unreachable": {
        "en": "I'm sorry, I could not reach the hospital staff from this call. Please call "
        "the hospital again.",
        "kn": "ಕ್ಷಮಿಸಿ, ಈ ಕರೆಯಿಂದ ಆಸ್ಪತ್ರೆ ಸಿಬ್ಬಂದಿಯನ್ನು ಸಂಪರ್ಕಿಸಲು ಆಗಲಿಲ್ಲ. ದಯವಿಟ್ಟು "
        "ಆಸ್ಪತ್ರೆಗೆ ಮತ್ತೆ ಕರೆ ಮಾಡಿ.",
        "hi": "माफ़ कीजिए, इस कॉल से अस्पताल के स्टाफ़ से संपर्क नहीं हो पाया। कृपया अस्पताल को "
        "फिर से कॉल कीजिए।",
    },
    "staff_already_asked": {
        "en": "I have already asked for a person to join. Please stay on the line.",
        "kn": "ಸಿಬ್ಬಂದಿಯನ್ನು ಈಗಾಗಲೇ ಕರೆದಿದ್ದೇನೆ. ದಯವಿಟ್ಟು ಲೈನ್‌ನಲ್ಲೇ ಇರಿ.",
        "hi": "मैंने स्टाफ़ को पहले ही बुला लिया है। कृपया लाइन पर बने रहिए।",
    },
    "staff_left": {
        "en": "The person from the hospital has left the call. I am asking the staff to "
        "join again. Please stay on the line.",
        "kn": "ಆಸ್ಪತ್ರೆಯ ಸಿಬ್ಬಂದಿ ಕರೆಯಿಂದ ಹೊರಗೆ ಹೋಗಿದ್ದಾರೆ. ಮತ್ತೆ ಸೇರಲು ಕೇಳುತ್ತಿದ್ದೇನೆ. "
        "ದಯವಿಟ್ಟು ಲೈನ್‌ನಲ್ಲೇ ಇರಿ.",
        "hi": "अस्पताल के स्टाफ़ कॉल से हट गए हैं। मैं उन्हें फिर से जुड़ने के लिए कह रही हूँ। "
        "कृपया लाइन पर बने रहिए।",
    },
    # staff chose "Anshin can carry on", or a front-desk person has finished
    "anshin_back": {
        "en": "Thank you for waiting. This is Anshin again. Is there anything else you need?",
        "kn": "ಕಾದಿದ್ದಕ್ಕೆ ಧನ್ಯವಾದ. ನಾನು ಅನ್ಶಿನ್, ಮತ್ತೆ ಮಾತನಾಡುತ್ತಿದ್ದೇನೆ. ಇನ್ನೇನಾದರೂ ಸಹಾಯ ಬೇಕಾ?",
        "hi": "इंतज़ार करने के लिए धन्यवाद। मैं अंशिन फिर से बोल रही हूँ। और कोई मदद चाहिए?",
    },
    # staff closed the case
    "case_closed": {
        "en": "The hospital staff have finished with this call. You can hang up now. Thank you.",
        "kn": "ಆಸ್ಪತ್ರೆ ಸಿಬ್ಬಂದಿ ಈ ಕರೆಯನ್ನು ಮುಗಿಸಿದ್ದಾರೆ. ನೀವು ಈಗ ಕರೆ ಕಟ್ ಮಾಡಬಹುದು. ಧನ್ಯವಾದ.",
        "hi": "अस्पताल के स्टाफ़ ने यह कॉल पूरी कर ली है। अब आप कॉल काट सकते हैं। धन्यवाद।",
    },
    "not_heard": {
        "en": "Sorry, I didn't catch that. Could you say it again?",
        "kn": "ಕ್ಷಮಿಸಿ, ಸರಿಯಾಗಿ ಕೇಳಿಸಲಿಲ್ಲ. ಇನ್ನೊಮ್ಮೆ ಹೇಳ್ತೀರಾ?",
        "hi": "माफ़ कीजिए, ठीक से सुनाई नहीं दिया। एक बार फिर बोलिए?",
    },
    # speech recognition keeps failing and there is no keypad (WhatsApp calls)
    "cannot_hear": {
        "en": "I'm sorry, I can't hear you properly on this call. The hospital staff will "
        "call you back.",
        "kn": "ಕ್ಷಮಿಸಿ, ಈ ಕರೆಯಲ್ಲಿ ನಿಮ್ಮ ಮಾತು ಸರಿಯಾಗಿ ಕೇಳಿಸುತ್ತಿಲ್ಲ. ಆಸ್ಪತ್ರೆ ಸಿಬ್ಬಂದಿ ನಿಮಗೆ "
        "ಕರೆ ಮಾಡುತ್ತಾರೆ.",
        "hi": "माफ़ कीजिए, इस कॉल पर आपकी आवाज़ ठीक से नहीं आ रही। अस्पताल का स्टाफ़ आपको कॉल करेगा।",
    },
    "call_again": {
        "en": "I'm sorry, I can't hear you properly on this call. Please call again.",
        "kn": "ಕ್ಷಮಿಸಿ, ಈ ಕರೆಯಲ್ಲಿ ನಿಮ್ಮ ಮಾತು ಸರಿಯಾಗಿ ಕೇಳಿಸುತ್ತಿಲ್ಲ. ದಯವಿಟ್ಟು ಮತ್ತೆ ಕರೆ ಮಾಡಿ.",
        "hi": "माफ़ कीजिए, इस कॉल पर आपकी आवाज़ ठीक से नहीं आ रही। कृपया फिर से कॉल कीजिए।",
    },
    "still_there": {
        "en": "Are you still there? Please tell me how I can help.",
        "kn": "ನೀವು ಲೈನ್‌ನಲ್ಲಿ ಇದ್ದೀರಾ? ಹೇಗೆ ಸಹಾಯ ಮಾಡಲಿ ಹೇಳಿ.",
        "hi": "क्या आप लाइन पर हैं? बताइए, मैं क्या मदद करूँ?",
    },
    # the answer takes long: after "one moment", so the caller does not think the line is dead
    "still_working": {
        "en": "I'm still checking. Thank you for waiting.",
        "kn": "ಇನ್ನೂ ನೋಡುತ್ತಿದ್ದೇನೆ. ಸ್ವಲ್ಪ ಲೈನ್‌ನಲ್ಲೇ ಇರಿ.",
        "hi": "मैं अभी देख रही हूँ। थोड़ा रुकिए।",
    },
    # no answer came, and no callback could be opened: promise nothing
    "try_again": {
        "en": "Sorry, that didn't work on my side. Could you tell me once more?",
        "kn": "ಕ್ಷಮಿಸಿ, ನನ್ನ ಕಡೆ ಏನೋ ತೊಂದರೆ ಆಯ್ತು. ಇನ್ನೊಮ್ಮೆ ಹೇಳ್ತೀರಾ?",
        "hi": "माफ़ कीजिए, मेरी तरफ़ से कुछ दिक्कत हुई। एक बार फिर बता दीजिए?",
    },
    # instead of a "booked" that the hospital's system has not confirmed
    "not_confirmed": {
        "en": "This is not confirmed yet. Shall I check the times again for you?",
        "kn": "ಇದು ಇನ್ನೂ ಖಚಿತವಾಗಿಲ್ಲ. ಸಮಯಗಳನ್ನು ಮತ್ತೊಮ್ಮೆ ನೋಡಲಾ?",
        "hi": "यह अभी पक्का नहीं हुआ है। क्या मैं समय फिर से देखूँ?",
    },
    # text-to-speech is down: only heard if it was made on an earlier call (line_cache.py)
    "voice_trouble": {
        "en": "I'm sorry, I'm having trouble speaking on this call. The hospital staff will "
        "call you back.",
        "kn": "ಕ್ಷಮಿಸಿ, ಈ ಕರೆಯಲ್ಲಿ ಮಾತನಾಡಲು ನನಗೆ ತೊಂದರೆ ಆಗುತ್ತಿದೆ. ಆಸ್ಪತ್ರೆ ಸಿಬ್ಬಂದಿ ನಿಮಗೆ ಕರೆ "
        "ಮಾಡುತ್ತಾರೆ.",
        "hi": "माफ़ कीजिए, इस कॉल पर मुझे बोलने में दिक्कत हो रही है। अस्पताल का स्टाफ़ आपको "
        "कॉल करेगा।",
    },
    "voice_trouble_call_again": {
        "en": "I'm sorry, I'm having trouble speaking on this call. Please call the hospital "
        "again.",
        "kn": "ಕ್ಷಮಿಸಿ, ಈ ಕರೆಯಲ್ಲಿ ಮಾತನಾಡಲು ನನಗೆ ತೊಂದರೆ ಆಗುತ್ತಿದೆ. ದಯವಿಟ್ಟು ಆಸ್ಪತ್ರೆಗೆ ಮತ್ತೆ ಕರೆ "
        "ಮಾಡಿ.",
        "hi": "माफ़ कीजिए, इस कॉल पर मुझे बोलने में दिक्कत हो रही है। कृपया अस्पताल को फिर से "
        "कॉल कीजिए।",
    },
    # the caller's connection dropped and came back
    "reconnected": {
        "en": "You're back on the line. Please go on.",
        "kn": "ಮತ್ತೆ ಸಂಪರ್ಕ ಸಿಕ್ಕಿತು. ಮುಂದುವರಿಸಿ.",
        "hi": "आप फिर से लाइन पर हैं। आगे बताइए।",
    },
    # staff are in the call but send no sound: never leave the caller in silence
    "staff_not_audible": {
        "en": "Someone from the hospital has opened your call, but there is no sound from them "
        "yet. Please stay on the line.",
        "kn": "ಆಸ್ಪತ್ರೆಯವರು ನಿಮ್ಮ ಕರೆ ತೆರೆದಿದ್ದಾರೆ, ಆದರೆ ಅವರ ಧ್ವನಿ ಇನ್ನೂ ಬರುತ್ತಿಲ್ಲ. ದಯವಿಟ್ಟು "
        "ಲೈನ್‌ನಲ್ಲೇ ಇರಿ.",
        "hi": "अस्पताल से किसी ने आपकी कॉल खोली है, लेकिन उनकी आवाज़ अभी नहीं आ रही। कृपया लाइन पर "
        "बने रहिए।",
    },
}
#: said in turn while the answer is on its way. The first is the engine's own line.
ONE_MOMENT: dict[str, list[str]] = {
    "en": ["One moment please.", "Okay, let me see.", "Sure, just a second."],
    "kn": ["ಒಂದು ನಿಮಿಷ.", "ಸರಿ, ನೋಡುತ್ತೇನೆ.", "ಆಯ್ತು, ಒಂದು ಕ್ಷಣ."],
    "hi": ["एक पल रुकिए।", "ठीक है, देखती हूँ।", "जी, बस एक सेकंड।"],
}


def line(key: str, lang: str) -> str:
    texts = LINES[key]
    return texts.get(lang, texts["en"])
