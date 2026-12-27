# S-02: Final check on AWS

**Owner:** All (Role A: Monalisha, Role B: Anurag, Role C: Jiten)  **Size:** M  **Needs:** all above  **Due:** 23:30 IST
**Status:** To do

## Goal
The six-step demo runs end to end on the AWS link, a backup video exists, and the code is frozen
under the tag `round-2`. This is what the judges see on 13–14 December.

## Keys and accounts needed
None new. Check that the server uses the **System User** WhatsApp token (the temporary token
expires after about 24 h, during judging).

## Files you may edit
- `plan.md` and task files (Status lines).
- `README.md` (final links: AWS link, `/try`, results, video).
- Nothing else. A bug found now gets a small fix by its owner, a redeploy, and the full check
  again.

## Files you must not touch
- Any code, unless a step fails and the owner fixes it.

## Steps
1. **Reset**: every `/dev` toggle off; demo data in a known state (ask Role B; re-seed if
   needed); the three demo phones on mobile data with WhatsApp open.
2. **The six-step demo** on `https://<host>`:
   1. Ravi's phone calls the WhatsApp test number and books a BP check-up for his mother, in
      Kannada. (Backup: a browser call from `/call` as Ravi.)
   2. The confirmation arrives on Lakshmi's WhatsApp.
   3. Lakshmi messages in Hindi to move the visit; Anshin knows her and moves it.
   4. A call says "chest pain since morning" (ಬೆಳಿಗ್ಗೆಯಿಂದ ಎದೆ ನೋವು); the agent stops and the
      nurse joins from `/dashboard/nurse`.
   5. On `/dev`, switch the booking service off; a booking attempt ends in a callback, never a
      false "booked". Switch it back on.
   6. Lakshmi's phone opens the installed patient PWA and shows the token.
3. Write pass/fail per step in Notes. Fix only what blocks a step; then run all six steps again.
4. **Backup video**: record the six steps (screen recording of the dashboard + the phone screens),
   3–5 minutes, with whatever works (WhatsApp call or the browser call for step 1). Upload it where
   the team keeps submission files and put the link in the README.
5. **Check the evidence**: `evals/results/conversations-2026-12-12.md`,
   `evals/results/calls-2026-12-12.md` and the STT results are committed; `/try` links to them.
6. **Check the safety of the public repo**: `git grep` for tokens and real phone numbers finds
   nothing; `.env` is not tracked.
7. **Freeze**: everything merged to `main`, the server runs `main`, then
   `git tag round-2 && git push origin round-2`. After the tag, only fixes the whole team agrees on.
8. Mark every task Done in `plan.md`.

## Done when
- [ ] All six steps pass on the AWS link in one run (step 1 by WhatsApp call, or by browser call
      if A-03 is not ready, and Notes says which).
- [ ] The backup video exists and the README links to it.
- [ ] The results files are committed and linked from `/try`.
- [ ] The tag `round-2` is on GitHub and the server runs that commit.
- [ ] No secret or real phone number is in git.

## Test
```bash
curl -s https://<host>/health
git ls-remote --tags origin round-2
git grep -n -E "AIza[0-9A-Za-z_-]{30}|EAA[A-Za-z0-9]{30}" || echo "no tokens"
```

## Notes
- **Finale:** use the demo in `plan.md` section 11 instead of the six steps above, and the tag
  `finale` instead of `round-2`.
(Pass/fail per step, what step 1 used, video link location.)

## Hand-off
Tell the team it is frozen. Keep the server running through 14 December; after judging, stop the
instance to save credit (`infra/AWS.md`).
