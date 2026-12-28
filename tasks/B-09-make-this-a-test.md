# B-09: "Make this a test"

**Owner:** Role B (name: Anurag), with Role C's format  **Size:** S  **Needs:** B-08, C-09  **Stage:** 2
**Status:** To do

## Goal
Any call can become a permanent test in the call lab's format.

## Files you may edit
- `services/api/app/` (an export endpoint), `apps/web/app/dashboard/calls/`.
- Role C's files, with their review: `evals/call_lab/`.
- Shared: `docs/CONTRACTS.md` + `models.py` + `types.ts`.

## Steps
1. Export the caller's lines and the expected result as a YAML scenario.
2. Replace every name, phone number, date of birth and ABHA number with test values. The repo is
   public, so the person checks the text on screen before they download it.
3. The expected result comes from what **should** have happened: the person picks it from a short
   list. A failed call must not turn its own mistake into the expected result.
4. The api never writes to the repo. The file is a download.

## Done when
- [ ] A failed call becomes a case that `make call-lab` runs.
- [ ] A test proves that no seeded name, number or date of birth is in the export.
- [ ] `make test` and `make lint` pass.

## Test
```bash
make test
make call-lab CASES="<the exported id>"
```

## Notes
(Anything that differs.)

## Hand-off
Demo step 5 uses it.
