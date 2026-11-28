---
description: Find and fix drift between CONTRACTS.md, models.py and types.ts
---

`docs/CONTRACTS.md` is the source of truth. Compare it with:
- `packages/anshin_core/anshin_core/models.py` (Pydantic: enums, `Event`, payload models, `PAYLOADS`)
- `apps/web/lib/types.ts` (TypeScript mirror)
- and, for REST shapes, what the routers in `services/api/app/routers/` actually return.

1. List every difference: missing or extra event types, payload fields, field names or optionality, enum values (JourneyState, Urgency, Channel, Actor, outcomes), REST response fields, speech service shapes, and LiveKit data topics.
2. For each one, decide which side is right. CONTRACTS.md wins, unless the code is clearly newer and intentional; in that case update CONTRACTS.md and say so.
3. Fix all three files so they match. Keep the edits minimal.
4. Run `make test`, then `cd apps/web && npm run typecheck && npm run lint`.
5. Report a table of drift found → what you changed, and anything you weren't sure about.
