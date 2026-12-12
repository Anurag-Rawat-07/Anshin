---
description: Do one specific plan.md task by ID (e.g. /task A-01)
argument-hint: <task ID, e.g. A-01 or C-02>
---

Do task **$ARGUMENTS** from `plan.md`.

1. Read `plan.md` and the root `CLAUDE.md`. Find the task whose ID is `$ARGUMENTS` and its file `tasks/<ID>-*.md`. If it doesn't exist, list the closest IDs and stop.
2. If its Status is Done, say so and stop.
3. Check its "Needs". If any needed task is not Done, say which ones and stop (unless the user explicitly told you to go ahead, for example with the simulator or a mock).
4. Write a short plan: the files to touch, and how you'll check the "Done when" list.
5. Set Status to "In progress" in the task file and in `plan.md`. Do the task inside its "Files you may edit" and the scope fence. If you must touch another role's files, say so explicitly. If it needs a key, stop and ask (see `CLAUDE.md`).
6. Run the definition-of-done checks: `make test`, `make lint`, and the task's own "Done when" list.
7. Set Status to "Done" in the task file and in `plan.md` only if every check passed (no other edits to `plan.md`).
8. Stop and report: what changed, each check's result (output for failures), and any remaining TODOs.
