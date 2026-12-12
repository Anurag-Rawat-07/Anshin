# apps/web (Role B; the patient app, the PWA files and `/try` are Role C)

Next.js 14 App Router + TypeScript (strict) + Tailwind + shadcn/ui (hand-written in `components/ui/`, `components.json` present).

- **Server components by default.** Add `"use client"` only where needed. Pages that fetch the API from the browser need it: `NEXT_PUBLIC_API_URL=http://localhost:8000` is reachable from the browser, not from inside the web container (DECISIONS #11). That is why the current data pages are client components.
- Use shadcn/ui primitives + Tailwind tokens from `app/globals.css`. No other UI kit.
- **Every patient-facing string goes through i18n**: `lib/i18n/{en,kn,hi}.json`, `useT()`, language switch `ಕ · ह · EN` (`LangSwitch`). Add the key to all three files. Staff-only screens may stay English.
- **Patient data uses `MaskedField`** (masked by default, "Reveal (logged)" calls `POST /api/audit/reveal`). Never render raw names or phone numbers from API data.
- **Show `KeyNotSetBanner` / "Voice models loading…" (`VoiceLoadingBanner`) instead of errors.** The keys that can be "not set" come from `/status` → `keys` (today LLM and WhatsApp; Sarvam after task A-01). Speech readiness is `loading`/`ready`/`down` from `/status` → `services.speech`.
- **Types come only from `lib/types.ts`** (mirrors `docs/CONTRACTS.md`). No ad-hoc response types in components. Contract change → update CONTRACTS.md, `anshin_core/models.py` and `types.ts` together.
- API calls go through `lib/api.ts`; live events through `useLiveEvents` (`lib/ws.ts`).
- LiveKit: `livekit-client` + `@livekit/components-react`, loaded client-only (`dynamic(..., { ssr: false })`). Data topics: `dtmf` (keypad), `captions`, `agent_status`.

Check before you finish: `npm run lint && npm run typecheck && npm run build` (and `npx prettier --check .`).
