# Demo script (≈5 minutes)

**Story:** Lakshmi Murthy is 64 and speaks Kannada. Her son Ravi calls to book her a BP check-up. On the day of the visit, Lakshmi calls about her token and mentions chest pain. Anshin stops mid-sentence and hands her to the duty nurse.

The seeded data already contains this journey (`jrn_lakshmi`), so every step can be shown even without keys. With keys set, steps 2 and 4 can be done live.

## 0. Setup (before the demo)

```bash
docker compose up --build      # no .env needed for the seeded walkthrough
```

Open http://localhost:3000. Point out the header chips: **LLM: not set, WHATSAPP: not set**. The app works anyway. Speech needs no key: it runs locally in the `speech` container. On a fresh machine, start the stack a few minutes early so the speech models finish downloading (`/call` shows "Voice models loading…" until then).

## 1. The dashboard (30 s)

- Show the stats (calls, bookings, sent to nurse, p95 latency) and the recent calls table.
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

## 6. Latency (20 s)

Go to `/dashboard/latency`: per-stage bars against the 1.5 s budget, plus p50 and p95. One turn is over budget on purpose (red), to show we measure honestly.
