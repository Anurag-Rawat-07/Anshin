# C-00: Finale setup

**Owner:** Role C (name: Jiten)  **Size:** S  **Needs:** —  **Stage:** 0
**Status:** Merged and tagged (the server deploy moves to the end of the finale: Jiten, 27 December)

## Goal
The repo says what we build in the finale: the scope, the order, and one task file per task. The
tag `finale-start` marks a working build that we can always go back to.

## Files you may edit
- `plan.md` (the scope change that Jiten approved on 27 December, and section 11), `CLAUDE.md`,
  `docs/FUTURE_SCOPE.md`, `docs/DECISIONS.md`, `docs/ARCHITECTURE.md` (one line), `tasks/`.

## Files you must not touch
- Any code.

## Steps
1. Commit the open notes in `tasks/C-01` and `tasks/C-02`.
2. Scope: LiveKit's WhatsApp connector replaces our own bridge; the call lab is in scope.
3. Add the finale tasks to `plan.md` section 11 and one file per task.
4. Merge, then tag `main` as `finale-start` and deploy that tag on the server.

## Done when
- [x] `plan.md` section 11 lists every finale task, and each one has a file in `tasks/`.
- [x] `CLAUDE.md`, `plan.md` and `docs/FUTURE_SCOPE.md` agree on the scope.
- [x] The pull request is merged (#17).
- [x] The tag `finale-start` is on GitHub.
- [ ] The AWS server runs the finale build (moved to the end, with S-02).

## Test
```bash
git ls-remote --tags origin finale-start
curl -s https://<host>/health
```

## Notes
- `tasks/A-03` still describes the old bridge. Its steps belong to Role A, so only a note at the
  top was added.

## Hand-off
C-04 starts next.
