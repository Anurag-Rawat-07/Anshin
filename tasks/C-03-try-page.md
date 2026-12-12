# C-03: "Try it" page for judges

**Owner:** Role C (name: Jiten)  **Size:** S  **Needs:** B-02, B-04  **Due:** 22:00 IST
**Status:** To do

## Goal
A judge who opens the AWS link knows in one minute what to try and how: the link, the demo
patients, the WhatsApp test number, and what to try, in that order. Judges have little time;
this page decides what they see.

## Keys and accounts needed
None. The WhatsApp test number is shown on the page (it is Meta's test number, and only listed
recipients can use it). No real phone number of a team member goes on the page or in git.

## Files you may edit
- New: `apps/web/app/try/page.tsx` (and a layout if needed).
- Strings for this page in `apps/web/lib/i18n/{kn,hi,en}.json` under a `try.` prefix (tell Role B).
- `README.md`: a short "Try it" section at the top that links to `https://<host>/try` (shared).

## Files you must not touch
- Other web pages, `apps/web/app/layout.tsx`, navigation components (ask Role B to add a "Try"
  link in the header if wanted).
- `services/`.

## Steps
1. **The link**: `https://<host>` and what each page is (`/dashboard`, `/call`, `/whatsapp`,
   `/patient`, `/dev`). Use the real host from B-02 (one config value or the page's own origin,
   not hard-coded in many places).
2. **Demo patients**: the seeded names, their language and what they are for (Ravi, the son,
   books for Lakshmi; Lakshmi, Kannada, high BP; …), from `data/seed/patients.json`. Masked as the
   rest of the UI masks them; no real numbers.
3. **The WhatsApp test number**: the number, and the honest limit: only 5 listed numbers can
   message or call it. Say that a judge who wants to try from their own phone can send us their
   number and we add it to one of the 2 free slots; otherwise, use the browser call and the
   WhatsApp simulator, which run the same engine.
4. **What to try**, in the order of the six-step demo (plan.md section 7): book in Kannada on a
   call, see the confirmation, move the visit in Hindi on WhatsApp, say "chest pain since
   morning" and watch the nurse queue, switch off booking on `/dev` and see the callback,
   open `/patient` and install it (Android prompt; iPhone: Share → Add to Home Screen).
5. **Evidence**: links to `evals/results/conversations-2026-12-12.md`,
   `evals/results/calls-2026-12-12.md` and the STT results on GitHub (fill in when they exist).
6. Make it work in kn/hi/en with the app's language switch, and on a phone screen.
7. `cd apps/web && npm run lint && npm run typecheck && npm run build`; `make lint`.

## Done when
- [ ] `https://<host>/try` loads on the AWS link, on a laptop and a phone, in all three languages.
- [ ] It shows, in order: the link, the demo patients, the test number (with the 5-number limit),
      what to try, and links to the results.
- [ ] The README's first screen links to `/try`.
- [ ] No real phone number of a team member is on the page or in git.

## Test
Open `https://<host>/try` on a phone and follow it as a judge would, from step 1 to the end.

## Notes
(Anything that differs.)

## Hand-off
Tell the team the page is live; S-02 checks it as the first thing a judge sees.
