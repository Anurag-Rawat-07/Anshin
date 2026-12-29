# B-04: WhatsApp send through the Cloud API

**Owner:** Role B (name: Anurag)  **Size:** M  **Needs:** B-03  **Due:** 21:00 IST
**Status:** Merged, PR #22. Tested against a fake Meta, and on 28 December with the real one: Meta accepts our
messages but does not deliver them (error 131031, its check of the business account is open)

## Goal
Every WhatsApp update in the outbox (booking confirmation, prep, token, reminders) reaches the
patient's real phone through Meta's Cloud API, with delivery status shown on the dashboard and
the SMS fallback kept. This is demo step 2.

## Keys and accounts needed
- `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_GRAPH_VERSION` (B-03).
- `DEMO_PHONE_MAP` (private): the real phones of the demo patients, agreed in S-01, only in the
  server and laptop `.env`. Format: `pat_ravi=91XXXXXXXXXX,pat_lakshmi=91YYYYYYYYYY`.

## Files you may edit
- `services/api/app/outbox_dispatcher.py`, new `services/api/app/whatsapp_cloud.py` (send +
  status handling), `services/api/app/routers/whatsapp_webhook.py` (statuses branch).
- `services/api/app/db/models.py` + a new Alembic migration (provider message id, status time).
- `services/api/app/db/seed.py`, `data/seed/` (apply `DEMO_PHONE_MAP`).
- `apps/web/` dashboard parts (outbox list and thread status, e.g. "read").
- Shared, your lines only: `anshin_core/config.py`, `.env.example`, `docs/CONTRACTS.md` +
  `anshin_core/models.py` + `apps/web/lib/types.ts` (outbox status gains `read`; same commit).

## Files you must not touch
- `packages/anshin_core/anshin_core/events/outbox.py` and the tools (Role C): the engine keeps
  enqueuing exactly as today.

## Steps
1. **Real phones for demo patients**: at seed time, read `DEMO_PHONE_MAP` and set those
   patients' `phone` and their `phone`/`whatsapp` channel identities (hashed as today) to the
   real numbers. Empty map → seed as today. Never log the numbers unmasked.
2. **Read the docs** (Cloud API "Send messages", "Template messages", webhooks "statuses") and
   note differences below. Send: `POST https://graph.facebook.com/<version>/<PHONE_NUMBER_ID>/messages`,
   bearer token, `{"messaging_product": "whatsapp", "to": "<digits>", "type": "text", "text": {"body": "…"}}`;
   the response has `messages[0].id`.
3. **Dispatcher**: when `WHATSAPP_TOKEN` is set, send WhatsApp rows through the Cloud API (httpx
   with a timeout from config), else the simulator as today. Keep the `whatsapp` failure toggle:
   on → SMS fallback as today, never call Meta.
4. **24-hour window**: free-form text works only within 24 h of the patient's last message to
   us. Keep the time of each patient's last inbound WhatsApp message (B-05 writes it; until then
   treat it as unknown = outside). Outside the window, send an approved template if the row's
   kind has one (`booking_confirmed` → `anshin_booking_confirmation`), else mark the row failed
   ("outside 24 h window, no approved template") and fall back to SMS.
5. **Template**: in WhatsApp Manager → **Message templates → Create**, category **Utility**,
   name `anshin_booking_confirmation`, languages English (`en`), Hindi (`hi`), Kannada (`kn`),
   body with variables (for example date, time, department, token link). Submit. Until it is
   approved, the demo patient sends "hi" to the test number first to open the window. Write the
   approval status in Notes.
6. **Store the message id** on the outbox row (new column, Alembic migration), status `sent`.
7. **Status webhooks** (`value.statuses[]`): find the row by message id and set `sent` →
   `delivered` → `read` (never go backwards); `failed` → the same SMS fallback as the toggle path
   (idempotency key `<key>:sms`, one SMS only). Note: Meta can accept a send (200) and fail it
   later in a status webhook (for example the 24-hour-window error), so the fallback must run from
   the webhook too. Publish `outbox.sent` / `whatsapp.message` events so the dashboard updates.
8. **Dashboard**: real messages show in the patient's thread (`/whatsapp` and the dashboard
   outbox list) with their live status.
9. Update `docs/CONTRACTS.md`, `models.py`, `types.ts` together (outbox status `read`, any new
   fields). `make test`, `make lint`, `make outbox-smoke` (local, simulator), redeploy.

## Done when
- [ ] On the AWS link, a booking for a demo patient puts a confirmation on that patient's real
      phone (inside the window: text; outside: the template once approved).
- [ ] The outbox row shows `sent` → `delivered` → `read` on the dashboard as the phone reads it.
- [x] With the `whatsapp` toggle on in `/dev`, the update goes by SMS (mock) once, no duplicate.
- [x] A send that Meta fails (for example to a non-recipient number) ends in exactly one SMS.
      *(Both checked with `make whatsapp-smoke`, a fake Meta.)*
- [ ] The template is submitted; its status is in Notes.
- [x] No real phone number in git; `make test` and `make lint` pass.

## Test
```bash
make outbox-smoke                                # local: toggle path still exactly one SMS
make whatsapp-smoke                              # local: 30 checks against a fake Meta
# on AWS: book through the WhatsApp simulator or a call for the demo patient, then watch
docker compose -f docker-compose.prod.yml logs -f api | grep -i -E "outbox|whatsapp"
```
Check the phone, then `https://<host>/dashboard` (outbox list).

## Notes
Built 28 December by Jiten, with Role B's permission. Code: `services/api/app/whatsapp_cloud.py`
(Meta) and `outbox_dispatcher.py` (rows, statuses, SMS).

- **No new version setting.** `WHATSAPP_CLOUD_API_VERSION` (A-03) is used for messages too.
- **Demo patients with made-up numbers stay in the simulator** (DECISIONS 41). Set
  `DEMO_PHONE_MAP` on the server, or Ravi and Lakshmi get nothing on a phone. It is applied at each
  start, so a restart of the api is enough.
- **The window** (DECISIONS 42): a WhatsApp call opens it too. So a confirmation after a call goes
  as normal text, and the template is only needed for a booking made in the browser.
- **The template, not submitted yet.** Name `anshin_booking_confirmation`, category Utility,
  languages `en`, `hi`, `kn`, two variables: `{{1}}` = patient and time, `{{2}}` = doctor and
  department. English body: "Your appointment is confirmed. {{1}}, with {{2}}. Reply here to change
  it." After Meta approves it, set `WHATSAPP_BOOKING_TEMPLATE=anshin_booking_confirmation`. The
  code takes the two values from lines 2 and 3 of `booking_confirmed` in `messages.yaml`; a test
  fails if C-11 changes those lines.
- **Not found in Meta's docs:** the limits for template values, and the field
  `biz_opaque_callback_data` on the send page (the status page describes it). If Meta refuses the
  field, statuses still match by message id.
- Template status: (write it here). Meta error codes seen: (write them here).

## Hand-off
Tell Role C (C-03 can describe the confirmation) and the team (demo step 2 works). B-05 starts.
