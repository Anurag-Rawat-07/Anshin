# services/api (Role B; the engine calls in `routers/whatsapp_sim.py` are reviewed with Role C)

The FastAPI gateway: dashboard APIs, channel endpoints, the `/ws/dashboard` hub, `/status`, and mock hospital systems under `/mock/*`.

- **Mocks keep real standard shapes:**
  - FHIR R4 resources and searchset Bundles in `mocks/fhir.py` (`Patient`, `Practitioner`, `Schedule`, `Slot`, `Appointment`, `DiagnosticReport` with a status and never a result, conditional create with `If-None-Exist`, 409 on a taken slot);
  - ABDM sandbox v3 shapes in `mocks/abha.py`.
  Swapping in a real system must stay a base-URL change (`FHIR_BASE_URL`, `ABHA_BASE_URL`, `BILLING_BASE_URL`).
- Mocks honour the chaos flags (e.g. `booking` → FHIR `POST /Appointment` returns 503).
- **Alembic only for schema changes.** Never `create_all`, never hand-edit a live DB. Generate with the command in the root `CLAUDE.md`, review the file, commit it.
- **The seed is idempotent** (`app/db/seed.py`, insert-if-absent, dates relative to today in IST). It runs on every start, so it must never fail the boot or duplicate rows.
- **Append-only tables (`journey_event`, `audit_log`) are never updated or deleted.** A DB trigger enforces it. Add new rows instead.
- **Patient data is encrypted in the database** (`db/crypto.py`, `PII_KEY`, DECISIONS #58). A new column that says who somebody is, or what they said, gets a `Sealed...` type. SQL cannot compare or sort it: search patients with `search_codes(...)` and `Patient.codes`, sort after loading. Check changes with `make pii-smoke`.
- **Every Reveal writes `audit_log`** (`routers/audit.py`). Any new endpoint that returns unmasked PII must do the same. Lists return masked values only (`app/masking.py`).
- **Handoff ladder (B-07):** `handoff_ladder.py` does what `anshin_core/handoff/ladder.py` decides, once a second. Only a person in the LiveKit room stops it, never a click or an LLM. Check changes with `make ladder-smoke`.
- **Clinic setup** (`routers/clinic.py`, DECISIONS #63): `clinic_sheet.py` reads the sheet and never guesses, `clinic_setup.py` replaces the doctors. A doctor is made inactive, never deleted. A new fact about the demo hospital must not be said for an uploaded clinic (`Hospital.meta["uploaded"]`). Check changes with `make clinic-smoke`.
- Every row and query carries `hospital_id` (`deps.HOSPITAL_ID`).
- `/status` must never fail: it reports keys (LLM, WhatsApp) separately from service health (including speech `loading`/`ready`).
- Endpoint or WS event shape changed → update `docs/CONTRACTS.md`, `anshin_core/models.py`, `apps/web/lib/types.ts` in the same commit.
- Browser-facing CORS origin is `http://localhost:3000` (`CORS_ORIGINS`).
