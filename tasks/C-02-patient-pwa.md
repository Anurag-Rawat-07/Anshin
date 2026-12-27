# C-02: Patient app as a PWA

**Owner:** Role C (name: Jiten)  **Size:** M  **Needs:** —  **Due:** 19:30 IST
**Status:** In progress (checked in Chrome on the AWS link; only the real-phone checks are open)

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
- [x] The dashboard and other pages have no manifest and no service worker (checked in Chrome:
      `/dashboard` has no manifest link, no controller and no registration).
- [x] Web lint, typecheck and build pass (also `prettier --check .`).

## Test
Chrome DevTools → Application → Manifest (no errors, scope `/patient`) and Service Workers
(scope `/patient`). Then a real Android phone and a real iPhone on `https://<host>/patient`.

## Notes
- **Checked on the laptop (12 Dec)**, production build in the web container, headless Chrome
  (a scratch script, not committed):
  - the service worker controls `/patient`, scope `http://localhost:3000/patient`; its cache
    has 37 entries: the shell (`/patient`, `/patient/offline`, manifest, 4 icons) and 30
    Next.js files (JS, CSS, fonts); **no** `/api`, `/ws`, `/mock`, `/status` or `/health`;
  - manifest errors: none; installability errors (`Page.getInstallabilityErrors`): none, and
    Chrome fired `beforeinstallprompt`, so the "Install" button showed;
  - offline (page offline **and** the web container stopped): `/patient`, `/patient/offline`
    and an uncached `/patient/...` all open and show "You are offline" in the chosen
    language, with the fonts from the cache;
  - iPhone user agent: the card "Tap Share, then Add to Home Screen" shows in the patient's
    language; with `navigator.standalone` the header, sign-in list, notes and card are hidden;
  - `/dashboard`: no manifest link, no service worker.
- **Checked on the AWS link (13 Dec)**, `https://anshin-codered.duckdns.org/patient`, headless
  desktop Chrome with Android and iPhone user agents (not real phones):
  - valid certificate, `http://` redirects to `https://`; the live `patient-sw.js` is the same
    file as in `main`; no page error and no failed request online;
  - the service worker controls `/patient` (scope `https://<host>/patient`); its cache has 36
    entries: 7 shell files and 29 Next.js files; **no** `/api`, `/ws`, `/mock`, `/status`,
    `/health` or `/webhooks`;
  - manifest errors: none; installability errors: none; `beforeinstallprompt` fired and the
    "Install" button showed;
  - all network blocked for the whole browser (page and service worker): `/patient`,
    `/patient/offline` and an uncached `/patient/...` all open and show "You are offline";
  - iPhone user agent: the card shows in kn, hi and en; with `navigator.standalone` the staff
    header, the sign-in list and the card are hidden;
  - `/dashboard`, `/call` and `/whatsapp`: no manifest link, no service worker.
  Still open, needs real phones: install and full-screen start on Android, "Add to Home Screen"
  on an iPhone, and airplane mode in the installed app. (Headless Chrome cannot emulate
  `display-mode: standalone`, so the Android installed view is not checked yet.)
- **Lighthouse has no PWA category any more** (removed in Lighthouse 12). Use DevTools →
  Application → Manifest (errors, installability) and Service Workers instead.
- **Offline behaviour:** pages are network first; offline, the service worker returns the
  cached page, then the cached `/patient` shell, then `/patient/offline`. The patient page
  itself shows the offline notice while `navigator.onLine` is false, so airplane mode shows
  "You are offline" (Done-when) and the app comes back by itself when the network returns.
- **Standalone view:** the staff header, the "Signed in as" list and "Things to try" are hidden
  with `@media (display-mode: standalone)`, and also with `html[data-standalone]` (set from
  `navigator.standalone` for older iPhones). The app fills the screen. The installed app opens
  as the last patient picked in the browser (`localStorage` `anshin.patient`), because it
  always starts at `/patient`. Pick the patient before installing.
- **Small differences from the steps:** the service worker registers only in production
  builds (`next dev` must not serve cached code; the compose web image is a production
  build). A short inline script in the patient layout keeps Chrome's `beforeinstallprompt`,
  which can fire before React loads. Theme and background colour `#F2F2F7` (the app's
  `ios-bg`). The manifest is `public/patient.webmanifest`, because Next 14 allows
  `manifest.ts` only at the app root. The patient layout sets `icons` (the favicon and the
  apple-touch-icon), which replaces the root favicon tag on `/patient` with the same file.
- **Cache version:** change `VERSION` in `public/patient-sw.js` to drop every cached file on the
  phones. Static files have build hashes in their names, so a deploy needs no version change.
- **For Role B (web owner):** new keys `pwa.*` in `lib/i18n/{en,kn,hi}.json` (appended, no
  other key changed). `app/layout.tsx` and `next.config.mjs` are unchanged.

## Hand-off
Tell the team: demo step 6 works. Add the install steps to the Try page in C-03.
