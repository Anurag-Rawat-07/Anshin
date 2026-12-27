# C-12: Evaluation report, diagram and product brief

**Owner:** Role C (name: Jiten)  **Size:** M  **Needs:** C-09  **Stage:** 4
**Status:** To do

## Goal
Every written deliverable that the judges ask for is in the repo and linked from the README and the
Try page.

## Files you may edit
- New: `docs/EVALUATION.md`, `docs/BRIEF.md`.
- `docs/ARCHITECTURE.md` and the README's Architecture section (change both together, N7),
  `README.md`.

## Files you must not touch
- Any code.

## Steps
1. **Evaluation report**: scenarios, success rate, escalation accuracy, latency and failures. Every
   number comes from a committed results file and links to it.
2. **Architecture diagram**, with WhatsApp calls and the handoff ladder.
3. **Product brief**: target user, workflow, deployment and path to production. Say plainly that an
   Indian +91 number still needs KYC.
4. **One table**: which parts are AI, which are fixed rules, and where people decide.
5. **A list of every mocked system.**

## Done when
- [ ] The five items are in the repo and linked from the README.
- [ ] Every number matches its results file, and the failures are listed.
- [ ] Nothing claims a feature that is not in `main`.

## Test
Open each link from the README. Compare each number with its results file.

## Notes
(Anything that differs.)

## Hand-off
S-02 checks the links and freezes the build.
