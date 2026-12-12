# C-02: Patient app as a PWA

**Owner:** Role C (name: Jiten)  **Size:** M  **Needs:** —  **Due:** 19:30 IST
**Status:** To do

## Goal
The patient app at `/patient` installs on Android and iPhone, opens full-screen like an app,
and shows an offline page when there is no network. This is demo step 6 (the patient sees the
token on their phone).

## Keys and accounts needed
None.

## Files you may edit
- `apps/web/app/patient/` (layout: manifest link, theme colour, service-worker registration;
  new offline page, for example `app/patient/offline/page.tsx`).
- `apps/web/components/patient/`, `apps/web/lib/patient.ts`.
- New PWA files: `apps/web/app/patient/manifest.ts` or `apps/web/public/patient.webmanifest`,
  `apps/web/public/patient-sw.js`, `apps/web/public/icons/` (192, 512, maskable 512).
- Patient-only strings in `apps/web/lib/i18n/{kn,hi,en}.json` under a `pwa.` prefix (tell Role B,
  who owns the rest of the web app).

## Files you must not touch
- Dashboard, call, WhatsApp and dev pages, `apps/web/app/layout.tsx`, `next.config.mjs` (Role B;
  ask if you need a header or config change).
- `services/api/`.

## Steps
1. **Manifest**, scoped to `/patient`: `name` "Anshin", `short_name` "Anshin",
   `start_url: "/patient"`, `scope: "/patient"`, `display: "standalone"`, `theme_color` and
   `background_color` from the app's palette, icons 192 px, 512 px and a 512 px `maskable` one.
   Link it only from the patient layout (Next 14 `metadata.manifest` in
   `app/patient/layout.tsx`, or a `<link>`), plus `appleWebApp` metadata and an
   `apple-touch-icon` for iPhone.
2. **Icons** from the existing `apps/web/app/icon.svg`: render the PNGs once with a one-off command
   (do not add a runtime dependency) and commit them. The maskable icon keeps the logo inside the
   safe zone (about 80% of the canvas) on a solid background.
3. **Service worker** `public/patient-sw.js`, registered only from the patient layout with
   `scope: "/patient"`:
   - pre-cache the app shell (`/patient`, the offline page, the icons, the Next.js static
     assets and fonts it needs; fonts are self-hosted by Next under `/_next/static/`);
   - navigation requests: network first, then the cached shell, then the offline page;
   - static assets: cache first;
   - **never cache** `/api/*`, `/ws/*` or any response with patient data; send them straight to
     the network.
   - Version the cache name and delete old caches on `activate`.
4. **Offline page** in kn/hi/en: "You are offline. Your token and visit details show again when
   you are back online. For anything urgent, call the hospital." Use the app's language switch.
5. **iPhone guidance** in kn/hi/en (iOS shows no install prompt): on iOS Safari, when not
   already standalone (`navigator.standalone`), show a small, dismissible card: "Tap Share, then
   Add to Home Screen". On Android, use the `beforeinstallprompt` event for an "Install" button.
6. **Standalone view**: the patient layout shows the staff `AppHeader`. When the app runs
   installed (`display-mode: standalone`), hide the staff navigation so it looks like a patient
   app.
7. Check with Lighthouse (Chrome DevTools → Lighthouse → PWA/installability) on
   `npm run build && npm start`, then on the AWS link (a service worker needs HTTPS or localhost).
8. `cd apps/web && npm run lint && npm run typecheck && npm run build`; `make lint`.

## Done when
- [ ] On the AWS link, Chrome on Android offers to install the app, and the installed app opens
      full-screen at `/patient`.
- [ ] On an iPhone, Safari → Share → Add to Home Screen gives an Anshin icon that opens
      full-screen at `/patient`; the guidance card shows in the chosen language.
- [ ] In airplane mode, the installed app opens and shows the offline page; no API response is in
      the cache (DevTools → Application → Cache Storage).
- [ ] The dashboard and other pages have no manifest and no service worker.
- [ ] Web lint, typecheck and build pass.

## Test
Chrome DevTools → Application → Manifest (no errors, scope `/patient`) and Service Workers
(scope `/patient`). Then a real Android phone and a real iPhone on `https://<host>/patient`.

## Notes
(Anything that differs.)

## Hand-off
Tell the team: demo step 6 works. Add the install steps to the Try page in C-03.
