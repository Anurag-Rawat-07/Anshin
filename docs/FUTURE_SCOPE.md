# Future scope

These are deliberately **not built** in the prototype. They are listed so nobody builds them by accident and reviewers know they are planned.

## Testing at scale
- A simulated-caller **console** (a web page that starts and watches test callers). The callers themselves are now in scope: the call lab, 60 scenarios with noise and barge-in, one command and one report (`plan.md` task C-09).
- A CI scenario suite: every demo journey and failure row replayed on each PR, with latency regression gates.

## Security and compliance
- **Cerbos** policy engine for staff and caller authorization (now: route-level checks only).
- **Postgres row-level security** per `hospital_id` (now: every row carries `hospital_id` and queries filter on it).
- **KMS and key rotation** for PII (now: columns encrypted with one key from `PII_KEY`, DECISIONS #58; masked in the UI, reveal is audit-logged).
- **MFA** for staff logins (now: no staff auth in the demo).
- **Hash-chained audit log** (now: simple append-only rows protected by a trigger).
- **DPDP consent flows** beyond the spoken recording notice: consent capture, withdrawal, data principal requests, retention jobs.

## Telephony and deployment
- **Exotel / SIP telephony** (real phone numbers, real DTMF). Now: browser WebRTC calls with a data-message keypad, and WhatsApp calls through LiveKit's connector (`plan.md`).
- **Managed AWS services** (ECS/EKS, RDS, ElastiCache, Secrets Manager). Now: one EC2 server with Docker Compose and LiveKit Cloud (`plan.md`).

## Observability
- **Langfuse** for LLM traces and evals, and an **OpenTelemetry collector**. Now: stage timings in Postgres + dashboard.

## Apps
- **React Native patient app**. Now: phone-width mobile web view at `/patient`.

## Also later
- A larger labelled kn/hi/en dataset for the e5 safety classifier; emotion2vec on by default after evaluation.
- Real ABDM sandbox auth (session tokens, encrypted login id): a subclass of `AbhaGateway` in `anshin_core/identity/abha.py`, and a tool that offers ABHA in a conversation.
- Warm transfer by phone: Anshin calls the nurse's own phone and briefs them there. Now: the nurse joins from the dashboard and reads the summary card; the browser reads it aloud once `plan.md` task B-10 lands.
