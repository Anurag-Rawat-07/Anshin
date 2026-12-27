# B-12: Phone lines page

**Owner:** Role B (name: Anurag)  **Size:** S  **Needs:** B-07  **Stage:** 3 (the first task to cut)
**Status:** To do

## Goal
Show that a new number is configuration, not new code: each line has a number, a type, a hospital, a
default language and a handoff ladder.

## Files you may edit
- `services/api/app/` (a `phone_line` table + migration, a small API), `apps/web/app/dashboard/`.
- Shared: `docs/CONTRACTS.md` + `models.py` + `types.ts`.

## Files you must not touch
- SIP and Exotel stay out of scope (`docs/FUTURE_SCOPE.md`).

## Steps
1. Table and page: number (masked), type (WhatsApp, phone or browser), language, ladder.
2. The ladder worker reads the line's ladder instead of the default.
3. Seed the browser line and the WhatsApp test number.
4. Say on the page that an Indian +91 number still needs KYC.

## Done when
- [ ] The page lists each line, and a change to a ladder changes who is rung.
- [ ] No real phone number is in git.
- [ ] `make test`, `make lint`, `make migrate-check` and the web build pass.

## Test
Change the backup person on the page, then make an urgent browser call and leave the alert alone.

## Notes
(Anything that differs.)

## Hand-off
Tell the team whether it is in the demo.
