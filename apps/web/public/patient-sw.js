/*
 * Service worker of the patient app (task C-02). Registered only from app/patient/layout.tsx
 * with scope "/patient", so the dashboard and the other pages never use it.
 *
 * - Install: cache the app shell (/patient, the offline page, the icons, the manifest) and the
 *   Next.js static files (JS, CSS, self-hosted fonts) that those two pages name.
 * - Pages (navigations): network first; offline -> the cached page, then the cached /patient
 *   shell, then the offline page. The patient page itself shows the offline notice when the
 *   phone has no network.
 * - Static files (/_next/static/, /icons/, the manifest): cache first. Their names change with
 *   each build, so a cached copy is never out of date.
 * - Everything else (the API, /ws, /mock, any other origin) is not handled here: it goes to
 *   the network and is never cached, because those responses carry patient data.
 *
 * Change VERSION to drop every cached file on the phones (old caches are deleted on activate).
 */
const VERSION = "v1";
const CACHE = `anshin-patient-${VERSION}`;
const SHELL = ["/patient", "/patient/offline"];
const FILES = [
  "/patient.webmanifest",
  "/icons/icon-192.png",
  "/icons/icon-512.png",
  "/icons/maskable-512.png",
  "/icons/apple-touch-icon.png",
];
// Next.js file names in the HTML: <script src>, <link href> and the inline page data.
const NEXT_FILE = /(?:\/_next\/)?static\/(?:chunks|css|media)\/[^"'\\\s)]+/g;
const NAV_TIMEOUT_MS = 5000;

self.addEventListener("install", (event) => {
  event.waitUntil(
    (async () => {
      const cache = await caches.open(CACHE);
      await cache.addAll(FILES);
      const files = new Set();
      for (const path of SHELL) {
        const res = await fetch(path, { cache: "no-store" });
        if (!res.ok) throw new Error(`${path}: HTTP ${res.status}`);
        const html = await res.clone().text();
        await cache.put(path, res);
        for (const m of html.matchAll(NEXT_FILE)) {
          files.add("/_next/" + m[0].replace(/^\/_next\//, ""));
        }
      }
      // A file that fails here is fetched (and cached) the first time a page needs it.
      await Promise.all([...files].map((f) => cache.add(f).catch(() => undefined)));
      await self.skipWaiting();
    })(),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      for (const key of await caches.keys()) {
        if (key.startsWith("anshin-patient-") && key !== CACHE) await caches.delete(key);
      }
      await self.clients.claim();
    })(),
  );
});

function isStatic(path) {
  return (
    path.startsWith("/_next/static/") ||
    path.startsWith("/icons/") ||
    path === "/patient.webmanifest"
  );
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return; // the API on another origin: network only
  if (/^\/(api|ws|mock)(\/|$)/.test(url.pathname)) return; // never cache patient data
  if (req.mode === "navigate") {
    event.respondWith(page(req, url.pathname));
  } else if (isStatic(url.pathname)) {
    event.respondWith(cacheFirst(req));
  }
});

async function page(req, path) {
  const cache = await caches.open(CACHE);
  try {
    const res = await Promise.race([
      fetch(req),
      new Promise((_, reject) => setTimeout(() => reject(new Error("timeout")), NAV_TIMEOUT_MS)),
    ]);
    // Keep the shell fresh. The pages hold no patient data: the app loads it from the API.
    if (res.ok && SHELL.includes(path)) await cache.put(path, res.clone());
    return res;
  } catch {
    return (
      (await cache.match(path)) ||
      (await cache.match("/patient")) ||
      (await cache.match("/patient/offline")) ||
      Response.error()
    );
  }
}

async function cacheFirst(req) {
  const cache = await caches.open(CACHE);
  const hit = await cache.match(req);
  if (hit) return hit;
  const res = await fetch(req);
  if (res.ok) await cache.put(req, res.clone());
  return res;
}
