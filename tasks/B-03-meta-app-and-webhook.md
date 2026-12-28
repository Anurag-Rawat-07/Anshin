# B-03: Meta app, test number and webhook

**Owner:** Role B (name: Anurag)  **Size:** M  **Needs:** B-02  **Due:** 19:30 IST
**Status:** In progress (2026-12-27): the webhook's calls part is built and tested by Role A; Role B's review, the
server keys and Meta's setup are open. Messages and statuses are handled since 28 December (B-04, B-05)

## Goal
Meta's real WhatsApp Cloud API talks to our server: the webhook on the AWS link is verified,
every POST is signature-checked, and messages, statuses and calls each go to the right handler.
Calling is on for the test number. B-04, B-05 and A-03 all build on this.

## Keys and accounts needed
Stop and ask the user for each one. Put them in `.env` on the server and your laptop; only the
names go in `.env.example`.
- `WHATSAPP_TOKEN`: first the temporary token from **API Setup** (expires after about 24 h); for
  the judging days a **System User** token: business.facebook.com → Settings → Users →
  **System users** → add (Admin) → **Assign assets** (the app + the WhatsApp account, full
  control) → **Generate token** with `whatsapp_business_messaging` and
  `whatsapp_business_management`, expiry "Never".
- `WHATSAPP_PHONE_NUMBER_ID`: API Setup → "Phone number ID" of the test number.
- `WHATSAPP_APP_SECRET`: App dashboard → **App settings → Basic → App secret → Show**.
- `WHATSAPP_VERIFY_TOKEN`: any random string we choose (`openssl rand -hex 16`).
- `WHATSAPP_GRAPH_VERSION` (not a secret): the version in the API Setup page's sample request
  (for example `v24.0`). The calling docs say the minimum is v17.0.

## Files you may edit
- `services/api/app/routers/whatsapp_webhook.py`, new helpers in `services/api/app/`.
- Shared, your lines only: `anshin_core/config.py` (the new settings), `.env.example`,
  `docs/CONTRACTS.md` (`/webhooks/whatsapp` row; the call event shape agreed with Role A).
- `infra/AWS.md` (the Meta setup steps, no secrets).

## Files you must not touch
- `services/agent/` (Role A). `packages/anshin_core/` outside
  `config.py`.

## Steps
1. **Create the app**: developers.facebook.com → **My Apps → Create app** → the WhatsApp
   ("Connect with customers through WhatsApp") use case → link or create a business portfolio →
   open **WhatsApp → API Setup**. Note the test number, its Phone number ID and the WhatsApp
   Business Account ID.
2. **Recipients**: API Setup → "To" → **Manage phone number list** → add the 3 team phones from
   S-01 (each owner reads out the code WhatsApp sends). Keep 2 slots free. Send `hello_world`
   from the API Setup page to each phone to check.
3. **Settings**: add `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET`, `WHATSAPP_GRAPH_VERSION`
   to `config.py` (empty defaults) and `.env.example`. The api must still start with them empty
   (the simulator stays in use).
4. **Verify (GET)**: fix the `TODO(jiten)` in `whatsapp_webhook.py`: answer `hub.challenge` only
   when `hub.mode == "subscribe"` and `hub.verify_token == WHATSAPP_VERIFY_TOKEN`; else 403.
5. **Signature (POST)**: read the raw body, compute
   `"sha256=" + HMAC_SHA256(WHATSAPP_APP_SECRET, raw_body).hexdigest()` and compare it in constant
   time with `X-Hub-Signature-256`. Wrong or missing → 401 and a log line. Answer 200 fast and do
   the work in the background (Meta retries slow webhooks; B-05 dedupes).
6. **Routing**: for each `entry[].changes[]`:
   - `field == "messages"`: `value.messages[]` → the receive handler (B-05; log only until
     then); `value.statuses[]` → the status handler (B-04; log only until then);
   - `field == "calls"`: hand each `value.calls[]` item (with `value.contacts`) to
     `on_call_event(call, contacts)` in a new `services/api/app/whatsapp_calls.py`. It only logs
     until A-03 connects it to LiveKit's WhatsApp connector (N13). An error there must not fail
     the webhook.
7. **Register the webhook**: App dashboard → **WhatsApp → Configuration** → Callback URL
   `https://<host>/webhooks/whatsapp`, Verify token = `WHATSAPP_VERIFY_TOKEN` → **Verify and
   save**. Then **Webhook fields → Manage** → subscribe **`messages`** and **`calls`**.
8. **Enable calling** on the test number (one time, from the server):
   `curl -X POST "https://graph.facebook.com/$WHATSAPP_GRAPH_VERSION/$WHATSAPP_PHONE_NUMBER_ID/settings" -H "Authorization: Bearer $WHATSAPP_TOKEN" -H "Content-Type: application/json" -d '{"calling":{"status":"ENABLED"}}'`.
   Expect `{"success": true}`. Check the docs' call-settings page first. If it fails, write the
   error in Notes. Things the 12 Dec docs check could not confirm: whether test numbers need the
   messaging-limit tier, and whether a payment method (credit line) on the WhatsApp account is
   needed. Never paste the token into a file; use the env vars.
9. **App mode**: if real webhooks do not arrive while the app is in Development mode, switch it
   to Live (needs a privacy-policy URL; ask Role C for the `/try` page link).
10. Write the Meta steps into `infra/AWS.md` (no secrets).
11. `make test`, `make lint`, redeploy (`bash infra/deploy.sh`).

## Done when
- [ ] Meta's dashboard says the callback URL is verified; `messages` and `calls` are subscribed.
- [ ] A message from a recipient phone to the test number shows a signed POST in the api log,
      routed to the messages branch.
- [ ] A POST with a wrong signature gets 401.
- [ ] A call from a recipient phone shows a `calls` webhook (`event: "connect"`) in the api log
      and reaches `on_call_event` (logged until A-03).
- [ ] Calling is enabled (`{"success": true}`) or Notes says exactly why not.
- [ ] With no WhatsApp keys, the stack starts and the simulator still works.

## Test
```bash
curl -s "https://<host>/webhooks/whatsapp?hub.mode=subscribe&hub.verify_token=wrong&hub.challenge=1" -o /dev/null -w "%{http_code}\n"   # 403
curl -s -X POST https://<host>/webhooks/whatsapp -H 'X-Hub-Signature-256: sha256=00' -d '{}' -o /dev/null -w "%{http_code}\n"         # 401
docker compose -f docker-compose.prod.yml logs -f api | grep -i webhook
```
Then send "hi" and make a call from a recipient phone.

## Notes
- **Checked on the live server, 27 December:** the GET check accepts any verify token (a wrong one
  gets 200), and POSTs have no signature check in the code. Steps 4 and 5 fix this, so deploy them
  before the callback URL is registered.
(Graph version used, calling result, app mode, anything that differs.)

## Hand-off
Tell Role A: verified call events reach `on_call_event` (A-03 can start). B-04 starts next.
