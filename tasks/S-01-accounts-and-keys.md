# S-01: Accounts and keys

**Owner:** All (Role A: Monalisha, Role B: Anurag, Role C: Jiten)  **Size:** S  **Needs:** —  **Due:** 15:30 IST
**Status:** To do

## Goal
Each person has the keys and accounts that their first task needs, in their own `.env`, and the
team agrees which 5 phone numbers go on the WhatsApp test number. Without this, no other task can
start.

## Keys and accounts needed
See the keys table in `plan.md` (section 6) for the exact steps. Who gets what first:

| Role | Gets first | For |
|---|---|---|
| A | `SARVAM_API_KEY`; `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | A-01, A-02 |
| B | AWS console login + EC2 key pair; DuckDNS subdomain; Meta developer account and app (`WHATSAPP_*`) | B-01, B-03 |
| C | `GEMINI_API_KEY` | C-01 |

Everyone needs `GEMINI_API_KEY` in their `.env` to test replies with the real LLM. Share keys
only through a private channel (a password manager or a direct message), never in git, a task
file, a commit message or a group chat that is saved in the repo.

## Files you may edit
- Your own `.env` (git-ignored). Copy it from `.env.example` first: `cp .env.example .env`.
- This file: only the Status line and the "Decisions" section below (no keys, no phone numbers).

## Files you must not touch
- Any tracked file with a key or a real phone number in it. `git status` must not show `.env`.

## Steps
1. Each person signs in to the accounts for their role (table above).
2. Each person creates their keys with the steps in `plan.md` section 6 and puts them in `.env`.
   The Claude session stops and asks you for each key; it never reads `.env` itself.
3. Agree the 5 WhatsApp test-number recipients:
   - 3 team phones (one per person). Two of them play the demo patients: **Ravi** (the son, he
     calls) and **Lakshmi** (the mother, she gets the confirmation and messages in Hindi).
   - Keep **2 slots free** for judges who want to try WhatsApp from their own phone.
   - Write down, outside git, which phone plays which demo patient. Role B turns this into
     `DEMO_PHONE_MAP` in the server `.env` (B-04). Example of the format only:
     `DEMO_PHONE_MAP=pat_ravi=91XXXXXXXXXX,pat_lakshmi=91YYYYYYYYYY`.
4. Each phone owner installs WhatsApp on the phone they will use and keeps it on mobile data for
   the call tests (A-03, A-04).
5. Role B checks that the AWS account is on the **Free plan** and shows the $100 credit.
6. Write the decisions below (who plays which patient, by role, not by number).

## Decisions
- Ravi (son) is played by: Role ____
- Lakshmi (mother) is played by: Role ____
- Free recipient slots kept for judges: 2

## Done when
- [ ] Role A has a working Sarvam key and LiveKit Cloud project keys in `.env`.
- [ ] Role B can sign in to AWS (Free plan, credit visible), has the `.pem` outside the repo, and
      has a Meta developer account.
- [ ] Role C has a working Gemini key in `.env`.
- [ ] The team agrees the recipient numbers and who plays Ravi and Lakshmi.
- [ ] `git status` shows no `.env` and no key anywhere in tracked files.

## Test
- Gemini: `make llm-smoke` (stack up) streams a reply instead of "Key not set: LLM".
- Sarvam: one TTS request from the Sarvam dashboard playground returns audio.
- LiveKit Cloud: the project dashboard opens and shows the key.
- `git grep -n -E "AIza[0-9A-Za-z_-]{30}|EAA[A-Za-z0-9]{30}"` finds nothing (Google and Meta
  token shapes).

## Hand-off
Tell Role A, B and C that their first task (A-01, B-01, C-01) can start. Role B keeps the phone
plan for B-04.
