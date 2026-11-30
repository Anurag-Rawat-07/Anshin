# Demo script (≈5 minutes)

**Story:** Lakshmi Murthy is 64 and speaks Kannada. Her son Ravi calls to book her a BP check-up. On the day of the visit, Lakshmi calls about her token and mentions chest pain. Anshin stops mid-sentence and hands her to the duty nurse.

The seeded data already contains this journey (`jrn_lakshmi`), so every step can be shown even without keys. With keys set, steps 2 and 4 can be done live.

## 0. Setup (before the demo)

```bash
docker compose up --build      # no .env needed for the seeded walkthrough
```

Open http://localhost:3000. Point out the header pill: **Key not set: LLM · demo script on**. The app works anyway: with no LLM key, the rule-based demo script answers calls and chats (book, move a visit, token, OPD timings), and every booking it proposes still goes through the guards. The cue card next to `/call` and `/whatsapp` lists lines to try. Speech needs no key: it runs locally in the `speech` container. On a fresh machine, start the stack a few minutes early so the speech models finish downloading (`/call` shows "Voice models loading…" until then).

## 1. The dashboard (30 s)

- Read the page top to bottom: the day's numbers, **Needs you now** (nurse cases and callbacks), **On the line**, then **Today** (calls, and the messages sent to patients). Seeded rows carry a *Sample* tag.
- Point out that patient names are masked: `L•••• M••••`.

## 2. The son books a BP check-up (90 s), *call_ravi_books_bp*

Open the call from the table.

- **Journey stepper:** Verify caller → Collect details → Offer and book → Confirm WhatsApp.
- **Transcript** is code-mixed Kannada/English ("ನಾಳೆ morning ಆದರೆ ಒಳ್ಳೆಯದು"). Toggle the English translation.
- **Tool log:** `lookup_patient` finds Lakshmi through the **family link** (son, `can_book = true`). `verify_caller` checks her DOB. `check_slots` took 840 ms, so it shows **holding line played**. Then `book_slot` and `send_confirmation`.
- Rule 1 → 2: *the LLM proposed `book_slot`, code checked verified + family link + idempotency + slot free + state, then it ran.*
- Click **Reveal (logged)** on the phone number, then show that `GET /api/audit` has the row.

*Live variant (keys set):* go to `/call`, pick **ಕ**, press *Call the hospital*. Anshin greets and offers "1 ಕನ್ನಡ, 2 हिंदी, 3 English": press **1** (or just start speaking Kannada; the first sentence sets the language for the whole call). Then speak the same lines.

## 3. WhatsApp picks up where the call stopped (30 s)

Go to `/whatsapp` and open Ravi's thread: the Kannada confirmation with prep instructions comes from an approved doc. Lakshmi's thread shows the visit-day token message.

Go to `/patient` (Lakshmi, ಕ): **token 14 · now serving 9 · 5 ahead · leave by 9:50**. Switch ಕ · ह · EN.

## 4. Chest pain → duty nurse (60 s), *call_lakshmi_chest*

- She asks about her token. Then: "ಬೆಳಿಗ್ಗೆಯಿಂದ ಸ್ವಲ್ಪ **ಎದೆ ನೋವು** ಇದೆ, **ಉಸಿರಾಟದ ತೊಂದರೆ** ಕೂಡ."
- **Safety signals:** keyword ಎದೆ ನೋವು + the e5 classifier → **HIGH**. Urgency never goes down.
- The reply shows **stopped mid-sentence**: only the words she actually heard are kept.
- The stepper shows **ESCALATED**: bookings are paused.
- Go to `/dashboard/nurse`: the summary card (64 F, Kannada, chest pain since morning, visit 11:00 with Dr. Rao, booked by son). Click **Accept**. Rule 3: a person confirms.

## 5. Failures don't drop the call (60 s)

- Show the Asha call (`call_asha_fhir_down`): FHIR failed twice, so Anshin created a callback and **never said "booked"**.
- Show the Farhan call: WhatsApp not delivered → **SMS fallback** (dashed bubble in `/whatsapp`).
- Go to `/dev` and flip **booking**. `curl -X POST localhost:8000/mock/fhir/Appointment ...` now returns 503. With keys set, a live booking falls back to a callback.

*Live variant (keys set), one toggle at a time on `/dev`, then switch it off again:*

| Toggle | Do this | The caller sees/hears |
|---|---|---|
| **stt** | On `/call`, get Anshin to offer slots, flip it on, then speak | Fallback model, then "Press 1 if Wednesday 2 December, 10:00, Dr. Ananya Rao works, or 2 for another time." Press **2** for the next slot, **1** to take it: the booking or reschedule runs through the normal tools and the WhatsApp confirmation follows. |
| **llm** | Say anything | "One moment please." after 1.2 s, one retry, then "The front desk will call you back within the hour." and a callback ticket (about 12 s). |
| **booking** | Pick a slot (WhatsApp is quickest) | "The booking system is having trouble… the front desk will call you back within the hour." A `book_slot failed twice` ticket keeps the details; never "booked". |
| **whatsapp** | Reschedule Farhan in `/patient` | The update arrives once by SMS (dashed bubble, "SMS fallback" badge). |
| **safety_classifier** | Say "I feel dizzy" | Keyword rules alone with a lower bar: MEDIUM becomes HIGH (`rules_only: true` on `urgency.changed`) → duty nurse. |

Scripted check without a browser: `make call-smoke CALLER=pat_ravi LANG_KEY=3 CHAOS=stt CHAOS_AT=3 CLIPS="tts:en:I want to move my mother's appointment to Wednesday morning.|tts:en:Her date of birth is the fourteenth of March, nineteen sixty two.|tts:en:The first one.|key:2|key:1"`.

## 5b. After the booking (45 s)

The api runs these on its own clock (IST): 19:00 the night before, 08:00 on the visit day, 08/13/20:00 for medicines. In the demo, run them now from `/dev` → **Journey follow-ups** (pick Farhan, or a patient you booked live):

- **Night before**: a reminder and the preparation instructions from the approved document, in the patient's language. Press it again: "already sent" (idempotency).
- **Visit day**: the journey moves to `QUEUE_VISIT_DAY` and the token goes out. Move the queue (`POST /mock/queue/now-serving/prac_rao {"now_serving": 11}`) and press again: a new token update.
- **Visit notes**: open that patient's call on the dashboard and fill **Visit notes** (e.g. Amlodipine 5 mg, after breakfast, morning, 30 days). The journey moves to `FOLLOW_UP`, the notes summary arrives on WhatsApp, and `/patient` shows the medicines.
- **Medicine reminder** (pick a dose time): "💊 … ರಾತ್ರಿಯ ಔಷಧಿ: …" in Kannada, copied from the doctor's words. Anshin never chooses a medicine.

## 6. Latency (hidden for now)

The latency view is off in the UI while there is no LLM key: with the demo script answering, there is no model reply to time, so the numbers would not mean much. The agent still records every turn's stage timings (`stage.timing` events, `GET /api/dashboard/latency`), and `apps/web/components/LatencyPanel.tsx` can show them again once a key is set.
