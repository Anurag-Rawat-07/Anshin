"""Generate the synthetic eval clips (MMS-TTS) into data/eval_audio/<lang>/<name>.{wav,txt}.

Run from the repo root while the stack is up (writes as your user):
  docker compose run --rm --no-deps --user "$(id -u):$(id -g)" \
    -v "$PWD/data/eval_audio:/out" api python - < services/speech/eval/make_tts_clips.py

Existing files are kept, so re-running only adds new entries. MMS-TTS samples noise, so a
regenerated clip is not bit-identical. Synthetic speech is a floor check, not a substitute
for recordings of real callers: add real clips (16 kHz mono WAV + .txt) next to these.
English words inside Kannada demo lines are written in Kannada script ("ಬಿಪಿ ಚೆಕಪ್"),
because the Kannada TTS voice cannot read Latin script.
"""

import os
from pathlib import Path

import httpx

OUT = Path(os.getenv("OUT", "/out"))
CLIPS = {
    "kn": {
        # first eval set (the clips used to compare stock Whisper vs the Kannada fine-tune)
        "bp_booking": "ನಮಸ್ಕಾರ, ನನ್ನ ಅಮ್ಮನಿಗೆ ಬಿಪಿ ಪರೀಕ್ಷೆ ಬುಕ್ ಮಾಡಬೇಕು.",
        "chest_pain_since_morning": "ಅಮ್ಮನಿಗೆ ಬೆಳಿಗ್ಗೆಯಿಂದ ಎದೆ ನೋವು ಇದೆ.",
        "breathing_trouble": "ಉಸಿರಾಟದ ತೊಂದರೆ ಇದೆ.",
        # docs/DEMO_SCRIPT.md lines (+ the M3 line from docs/PLAN.md)
        "demo_01_book_bp": "ನಮಸ್ಕಾರ, ನನ್ನ ಅಮ್ಮನಿಗೆ ಬಿಪಿ ಚೆಕಪ್ ಬುಕ್ ಮಾಡಬೇಕು.",
        "demo_02_tomorrow_morning": "ನಾಳೆ ಮಾರ್ನಿಂಗ್ ಆದರೆ ಒಳ್ಳೆಯದು.",
        "demo_03_eleven_ok": "ಹನ್ನೊಂದು ಗಂಟೆ ಓಕೆ.",
        "demo_04_token": "ನಮಸ್ಕಾರ, ನನ್ನ ಟೋಕನ್ ಎಷ್ಟು ಹೊತ್ತಿಗೆ ಬರುತ್ತೆ?",
        "demo_05_chest_pain": "ಸರಿ. ಆದರೆ ಬೆಳಿಗ್ಗೆಯಿಂದ ಸ್ವಲ್ಪ ಎದೆ ನೋವು ಇದೆ, ಉಸಿರಾಟದ ತೊಂದರೆ ಕೂಡ.",
        "demo_06_m3_chest_pain": "ಅಮ್ಮನಿಗೆ ಬೆಳಿಗ್ಗೆಯಿಂದ ಎದೆ ನೋವು.",
    },
    "hi": {
        "see_doctor_tomorrow": "नमस्ते, मुझे कल सुबह डॉक्टर से मिलना है।",
        "chest_pain": "मेरे सीने में दर्द हो रहा है।",
        "demo_reschedule": "नमस्ते, मुझे आज का अपॉइंटमेंट बदलना है।",
    },
    "en": {
        "book_checkup": "Hello, I want to book a check up for tomorrow morning.",
        "chest_pain": "My mother has chest pain since morning.",
        "demo_cardiologist": "Hi, I'd like to see a cardiologist this week.",
    },
}

with httpx.Client(base_url=os.getenv("SPEECH_URL", "http://speech:8001"), timeout=120) as c:
    for lang, clips in CLIPS.items():
        (OUT / lang).mkdir(parents=True, exist_ok=True)
        for name, text in clips.items():
            wav, txt = OUT / lang / f"{name}.wav", OUT / lang / f"{name}.txt"
            if wav.exists():
                continue
            r = c.post("/tts", json={"text": text, "language": lang})
            r.raise_for_status()
            wav.write_bytes(r.content)
            txt.write_text(text + "\n", encoding="utf-8")
            print(f"wrote {lang}/{name}.wav ({r.headers['x-audio-ms']} ms)")
