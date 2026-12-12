---
description: Pick and do the next unblocked plan.md task for role A, B or C
argument-hint: a | b | c
---

Do the next task from `plan.md` for **Role $ARGUMENTS**.

1. If `$ARGUMENTS` isn't `a`, `b` or `c` (any case), stop and ask which role.
2. Read `plan.md` and the root `CLAUDE.md`.
3. In the task table, pick the **first** task that is not Done whose Owner is that role (`S-` tasks count for every role), in the order of the timeline, and only if every task in its "Needs" is Done. Skip blocked tasks and say what blocks them.
4. Read its file `tasks/<ID>-*.md`. Say which task you picked and why, then write a short plan (files to touch, how you'll check "Done when").
5. Set Status to "In progress" in the task file and in `plan.md`. Do the task inside its "Files you may edit" and the scope fence in `CLAUDE.md`. If you must touch another role's files, say so explicitly. If it needs a key, stop and ask (see `CLAUDE.md`).
6. Run the definition-of-done checks: `make test`, `make lint`, and the task's own "Done when" list.
7. Only if all of them pass, set Status to "Done" in the task file and in `plan.md` (nothing else in `plan.md`).
8. Stop and report: the task ID, what changed (files), how each check went (with output for failures), anything left as TODO, and the next unblocked task for this role. Don't start it.
