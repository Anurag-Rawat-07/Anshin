---
description: Pick and do the next unblocked docs/PLAN.md task for anurag or jiten
argument-hint: anurag | jiten
---

Do the next task from `docs/PLAN.md` for **$ARGUMENTS**.

1. If `$ARGUMENTS` isn't `anurag` or `jiten`, stop and ask which owner.
2. Read `docs/PLAN.md` and the root `CLAUDE.md`.
3. Pick the **first unchecked** task for that owner. Tasks starting `A` are anurag's, `J` are jiten's, and `B` tasks count for both. Pick it in the sequence of the "Order of work" table (step 1 first, left to right within the owner's column), and only if every task in its "Needs" is ticked. Skip blocked tasks and say what blocks them.
4. Say which task you picked and why, then write a short plan (files to touch, how you'll verify the "Done when").
5. Implement it, staying inside the task's scope and the scope fence in `CLAUDE.md`. If you must touch the other owner's folders, say so explicitly.
6. Run the definition-of-done checks: `make test`, `make lint`, the task's own "Done when" check, and `/verify` (no-`.env` boot, localhost:3000 and :8000/health).
7. Only if all of them pass, tick the task's box in `docs/PLAN.md` (change `- [ ]` to `- [x]`, nothing else).
8. Stop and report: the task ID, what changed (files), how each check went (with output for failures), anything left as TODO, and what the next unblocked task would be. Don't start it.
