# B-08: Call and handoff review

**Owner:** Role B (name: Anurag)  **Size:** L  **Needs:** B-07  **Stage:** 2
**Status:** To do

## Goal
A supervisor can replay any call and see at once what went right and wrong.

## Keys and accounts needed
- The LLM key, for the tone judge. Without it the page works and shows "Key not set".

## Files you may edit
- `services/api/app/` (a recording table + migration, upload and playback, checks, a daily delete
  job), `apps/web/app/dashboard/calls/`, `apps/web/components/`.
- `docker-compose.yml`, `docker-compose.prod.yml` (a volume for recordings).
- Role C's files, with their review: `prompts/holding_lines.yaml` (the recording notice).
- Shared: `docs/CONTRACTS.md` + `models.py` + `types.ts`; `config.py`, `.env.example`.

## Files you must not touch
- `services/agent/` (Role A). It must send the audio; see Notes.

## Steps
1. **Timeline**: transcript, tool calls, urgency changes and reply time per turn, in one list.
2. **Code checks**: the booking matches the schedule; the caller was verified before any detail was
   shared; no booking after an escalation; every fact has a source.
3. **Handoff record**: who was rung, when, who answered, how long the caller waited (from B-07).
4. **Tone judge**: tone, clarity and unnecessary questions only, on request. The page says that it
   does not judge safety.
5. **Recording notice first**: add it to the fixed greeting before any audio is saved.
6. **Audio**: an internal upload endpoint (two channels: caller and Anshin), a player, and a delete
   date (`RECORDING_RETENTION_DAYS`, default 7). Each playback writes `audit_log`.

## Done when
- [ ] Any call opens with its timeline, checks and handoff record.
- [ ] A call that breaks a rule shows a failed check (tested with a made-up bad call).
- [ ] An uploaded test recording plays, and the delete job removes it after its date.
- [ ] `make test`, `make lint`, `make migrate-check` and the web build pass.

## Test
```bash
make test && make migrate-check
cd apps/web && npm run lint && npm run typecheck && npm run build
```

## Notes
- Real calls have audio only after the agent sends it (`plan.md` section 11).

## Hand-off
B-09 adds its button to this page.
