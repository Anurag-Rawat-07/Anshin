# Future scope

These are deliberately **not built** in the prototype. They are listed so nobody builds them by accident and reviewers know they are planned.

## Testing at scale
- A simulated-caller test console with 50+ scripted callers (accents, code-mixing, noise, barge-in).
- A CI scenario suite: every demo journey and failure row replayed on each PR, with latency regression gates.

## Security and compliance
- **Cerbos** policy engine for staff and caller authorization (now: route-level checks only).
- **Postgres row-level security** per `hospital_id` (now: every row carries `hospital_id` and queries filter on it).
- **KMS / field-level encryption** for PII (now: plain columns, masked in the UI, reveal is audit-logged).
- **MFA** for staff logins (now: no staff auth in the demo).
- **Hash-chained audit log** (now: simple append-only rows protected by a trigger).
- **DPDP consent flows** beyond the spoken recording notice: consent capture, withdrawal, data principal requests, retention jobs.

## Telephony and deployment
- **Exotel / SIP telephony** (real phone numbers, real DTMF). Now: browser WebRTC + data-message keypad.
- **AWS deployment** (ECS/EKS, RDS, ElastiCache, managed LiveKit / LiveKit Cloud, secrets manager).

## Observability
- **Langfuse** for LLM traces and evals, and an **OpenTelemetry collector**. Now: stage timings in Postgres + dashboard.

## Apps
- **React Native patient app**. Now: phone-width mobile web view at `/patient`.

## Also later
- Fine-tuned IndicBERT safety head and labelled kn/hi/en dataset; emotion2vec on by default after evaluation.
- Real ABDM sandbox auth (gateway session tokens), real WhatsApp templates approval.
- Nurse "join call" into the live LiveKit room with warm-transfer audio.
- GPU speech (larger Whisper, faster TTS) to reach the deck's 1.1 s target; a fine-tuned Kannada Whisper.
