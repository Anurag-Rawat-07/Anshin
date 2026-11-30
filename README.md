# Anshin

**Anshin** is a multilingual (Kannada, Hindi, English) AI voice receptionist for Indian hospitals and clinics. Patients call in (in this demo, from the browser over WebRTC) or message on WhatsApp (in this demo, a simulated inbox). Anshin checks who they are, registers and books them, and confirms on WhatsApp. Anything clinical goes to a duty nurse. Hospital staff can watch every call live on a dashboard.

Three rules run through the whole system:

1. **The LLM only proposes.** It suggests replies and tool calls.
2. **Code decides.** The journey state machine and the tool guards approve or refuse each proposal.
3. **People confirm.** The duty nurse or the front desk takes over anything clinical or uncertain.

## Screenshots

These were taken on a fresh `docker compose up --build` with no `.env` (seeded demo data), except the WhatsApp follow-ups.

| | |
|---|---|
| ![Dashboard](docs/screenshots/dashboard.png) **Dashboard**: live calls, callbacks, messages to patients, live events. With no keys, a banner says which key is missing. | ![Call detail](docs/screenshots/call-detail.png) **Call detail**: the journey stepper, a Kannada/English transcript with translation, and the tool log (the LLM proposes, code decides). |
| ![Nurse queue](docs/screenshots/nurse-queue.png) **Duty nurse queue**: chest pain stopped the call. The nurse can join the live call, accept, or resolve. | ![Patient app](docs/screenshots/patient-app.png) **Patient app** (kn/hi/en): token, visit, medicines, reschedule, call staff. |
| ![WhatsApp follow-ups](docs/screenshots/whatsapp-followups.png) **WhatsApp simulator**: after the visit, the visit-day token, the doctor's notes and a medicine reminder in Kannada. | ![Failure toggles](docs/screenshots/dev-failures.png) **/dev**: each failure toggle and what Anshin does when that service fails; follow-up steps can also be run on demand. |

## Run it (one command, no `.env`)

```bash
docker compose up --build
```

Then open **http://localhost:3000**. The dashboard loads with seeded demo journeys.

| URL | What |
|---|---|
| http://localhost:3000 | Staff dashboard (redirects to `/dashboard`) |
| http://localhost:3000/call | "Call the hospital": browser WebRTC call + on-screen keypad |
| http://localhost:3000/whatsapp | Simulated WhatsApp inbox |
| http://localhost:3000/patient | Patient mobile app (token, visit, medicines, reschedule, call me back; kn/hi/en). Works with no API key |
| http://localhost:3000/dev | Failure toggles + key status |
| http://localhost:8000/docs | API + every mock (`/mock/fhir`, `/mock/abha`, ...) |
| http://localhost:8000/status | Keys set / not set, service health |
| ws://localhost:8000/ws/dashboard | Live events |
| ws://localhost:7880 | LiveKit (dev mode, key `devkey` / `secret`) |

Ports used: `3000` web, `8000` api, `7880` + `7881/tcp` + `50000-50100/udp` LiveKit. The speech, safety, Postgres and Redis services are internal only.

### Voice runs locally (no keys)

Speech to text (faster-whisper) and text to speech (female SYSPIN voices) run on CPU in the `speech` container, so a browser call works with **no API keys**. Kannada uses a Kannada fine-tuned Whisper (`vasista22/whisper-kannada-small`); Hindi and English use stock Whisper `small`. The first start downloads the models (~3 GB, converting the Kannada ones to int8) into the `speech_models` Docker volume, which takes a few minutes. Until then `/call` shows **"Voice models loading…"** and `/status` reports `services.speech.status = "loading"`. Later starts are fast. Only the LLM needs a key: without it, Anshin still hears the caller (captions + safety check) and says that its key isn't set.

### Behaviour when a key is missing

The app starts and shows its main screen **without any secret keys**. Speech is local and never needs one. Features that need a key show a **"Key not set: NAME"** banner, and the header shows whether the LLM is connected or the demo script is answering. No service exits because a key is missing:

| Key | Without it |
|---|---|
| `LLM` (`GEMINI_API_KEY`, or `OPENAI_COMPATIBLE_*`) | The demo script answers instead (`DEMO_SCRIPT=true`): calls and WhatsApp can book, move a visit, give a token or the OPD timings, through the same guards. With `DEMO_SCRIPT=false` the agent only listens and WhatsApp replies say "Key not set". |
| `WHATSAPP` (`WHATSAPP_TOKEN` + `WHATSAPP_PHONE_NUMBER_ID`) | The simulated inbox at `/whatsapp` is used instead. |

### How to add a key

```bash
cp .env.example .env        # never commit .env (it is gitignored)
# edit .env, e.g. GEMINI_API_KEY=...
docker compose up -d        # recreates the containers whose env changed
```

To switch the LLM to Groq or OpenAI, change config only: set `LLM_PROVIDER=openai_compatible`, `OPENAI_COMPATIBLE_BASE_URL`, `OPENAI_COMPATIBLE_API_KEY` and `LLM_MODEL`.

Speech is tuned with `WHISPER_MODEL` (Hindi/English, default `small`), `WHISPER_MODEL_KN` (Kannada, default `vasista22/whisper-kannada-small`; `vasista22/whisper-kannada-tiny` is ~4x faster), the fallbacks `WHISPER_FALLBACK_MODEL` / `WHISPER_FALLBACK_MODEL_KN`, and `TTS_ENGINE` (`mms`, or `indic_parler` built with `docker compose build --build-arg INSTALL_PARLER=true speech`).

### Make targets

```
make up      # build + start in the background
make down    # stop (keeps the DB volume)
make clean   # stop and drop the DB volume (fresh seed next start)
make logs    # follow logs
make seed    # re-run the idempotent seed
make test    # anshin_core unit tests in a clean Python 3.11 container
make lint    # ruff + black --check, eslint + prettier --check
make stt-eval  # speech-to-text CER/WER + time per clip on data/eval_audio (stack must be up)
```

## Repository layout

```
docker-compose.yml   one command: postgres, redis, livekit, api, safety, speech, agent, web
packages/anshin_core shared Python engine (state machine, tools, safety, adapters)   Anurag
services/api         FastAPI gateway: dashboard APIs, channels, WS hub, mocks       Jiten (+ Anurag wiring)
services/agent       LiveKit Agents worker: the streaming voice pipeline             Anurag
services/safety      e5 classifier / emotion2vec (flagged) safety service           Anurag
services/speech      local STT (faster-whisper) + TTS (SYSPIN), CPU, no keys         Anurag
apps/web             Next.js 14 dashboard, call page, WhatsApp sim, patient view      Jiten
data/                seed data, approved hospital docs, safety keywords (read-only)
docs/                architecture, contracts, ownership, demo script, decisions
```

## Who owns what

See [docs/OWNERSHIP.md](docs/OWNERSHIP.md). In short: **Anurag** owns the agentic AI side (voice pipeline, local speech service, LLM agent, state machine, tools, safety, RAG, failure handling). **Jiten** owns the web side (dashboard, call page, WhatsApp simulator, patient view, dashboard APIs, mocks, seed data). Both work against [docs/CONTRACTS.md](docs/CONTRACTS.md). Stubs are marked `TODO(anurag)` or `TODO(jiten)`.

## Credits

Anshin's voice in Kannada, Hindi and English uses the female VITS voices from the [SYSPIN project](https://huggingface.co/SYSPIN) (SPIRE Lab, IISc Bengaluru), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). They are used unchanged; `services/speech/speech/syspin.py` runs them with a speaking-rate control.

## More

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): the three rules, engine diagram, voice pipeline, failure table
- [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md): the demo story
- [docs/DECISIONS.md](docs/DECISIONS.md): why things are the way they are
- [docs/FUTURE_SCOPE.md](docs/FUTURE_SCOPE.md): what is deliberately not built yet
