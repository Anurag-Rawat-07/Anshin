---
description: Do one specific docs/PLAN.md task by ID (e.g. /task A2.0)
argument-hint: <task ID, e.g. A2.0 or J1.5>
---

Do task **$ARGUMENTS** from `docs/PLAN.md`.

1. Read `docs/PLAN.md` and the root `CLAUDE.md`. Find the task whose ID is `$ARGUMENTS`. If it doesn't exist, list the closest IDs and stop.
2. If it's already ticked, say so and stop.
3. Check its "Needs". If any needed task is unticked, say which ones and stop (unless the user explicitly told you to go ahead anyway).
4. Write a short plan: the files to touch, and how you'll verify the "Done when" check.
5. Implement it within the task's scope and the scope fence. If you must touch the other owner's folders, say so explicitly.
6. Run the definition-of-done checks: `make test`, `make lint`, the task's own "Done when" check, and `/verify`.
7. Tick the box in `docs/PLAN.md` only if every check passed (`- [ ]` → `- [x]`, no other edits).
8. Stop and report: what changed, each check's result (output for failures), and any remaining TODOs.
