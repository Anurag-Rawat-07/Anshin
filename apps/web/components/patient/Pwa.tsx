"use client";

import Image from "next/image";
import { useEffect, useState } from "react";
import { Share, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useT } from "@/lib/i18n";
import { DISMISS_KEY, HIDE_INSTALLED } from "./pwaShared";

/**
 * The patient app as an installable PWA (task C-02). Used only by app/patient/layout.tsx.
 *
 * - registers public/patient-sw.js with scope "/patient" (production builds only, so
 *   `next dev` never serves stale code);
 * - Android / desktop Chrome: an "Install" button from the `beforeinstallprompt` event;
 * - iPhone / iPad (no install prompt on iOS): "Tap Share, then Add to Home Screen";
 * - nothing when the app already runs installed, or after "Not now".
 */

/** Chrome's install prompt event (not in the DOM types). */
interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
}

declare global {
  interface Window {
    __anshinInstall?: BeforeInstallPromptEvent;
  }
  interface Navigator {
    standalone?: boolean; // iOS Safari: true when opened from the home screen
  }
}

function isStandalone(): boolean {
  return window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
}

function isIos(): boolean {
  const ua = navigator.userAgent;
  // iPadOS reports itself as a Mac; a touch screen tells them apart.
  return /iphone|ipad|ipod/i.test(ua) || (/macintosh/i.test(ua) && navigator.maxTouchPoints > 1);
}

/** False while the phone has no network (airplane mode). */
export function useOnline(): boolean {
  const [online, setOnline] = useState(true);
  useEffect(() => {
    const update = () => setOnline(navigator.onLine);
    update();
    window.addEventListener("online", update);
    window.addEventListener("offline", update);
    return () => {
      window.removeEventListener("online", update);
      window.removeEventListener("offline", update);
    };
  }, []);
  return online;
}

export function PwaSetup() {
  const t = useT();
  const [prompt, setPrompt] = useState<BeforeInstallPromptEvent | null>(null);
  const [ios, setIos] = useState(false);
  const [show, setShow] = useState(false);
  const online = useOnline();

  useEffect(() => {
    if (process.env.NODE_ENV === "production" && "serviceWorker" in navigator) {
      navigator.serviceWorker.register("/patient-sw.js", { scope: "/patient" }).catch(() => {
        /* no service worker (old browser, or http on a LAN address): the app still works */
      });
    }
    if (isStandalone()) {
      // iOS before 16.4 may not match the display-mode media query: mark the page instead.
      document.documentElement.dataset.standalone = "1";
      return;
    }
    try {
      if (localStorage.getItem(DISMISS_KEY) === "1") return;
    } catch {
      /* storage blocked: show the card */
    }
    setIos(isIos());
    setShow(true);
    const take = () => setPrompt(window.__anshinInstall ?? null);
    const installed = () => {
      setPrompt(null);
      setShow(false);
    };
    take();
    window.addEventListener("anshin-install", take);
    window.addEventListener("appinstalled", installed);
    return () => {
      window.removeEventListener("anshin-install", take);
      window.removeEventListener("appinstalled", installed);
    };
  }, []);

  const dismiss = () => {
    setShow(false);
    try {
      localStorage.setItem(DISMISS_KEY, "1");
    } catch {
      /* ignore */
    }
  };
  const install = async () => {
    if (!prompt) return;
    await prompt.prompt();
    const { outcome } = await prompt.userChoice;
    window.__anshinInstall = undefined;
    setPrompt(null);
    if (outcome === "accepted") setShow(false);
  };

  if (!show || !online || (!ios && !prompt)) return null;
  return (
    <div className={`mx-auto max-w-7xl px-4 pt-4 ${HIDE_INSTALLED}`}>
      <div
        role="region"
        aria-label={t("pwa.install_title")}
        className="flex items-center gap-3 rounded-xl border border-border bg-card p-3 shadow-sm"
      >
        <Image
          src="/icons/icon-192.png"
          alt=""
          width={40}
          height={40}
          unoptimized // the file itself, which the service worker caches
          className="h-10 w-10 shrink-0"
        />
        <div className="min-w-0 flex-1 text-sm">
          <p className="font-semibold">{t("pwa.install_title")}</p>
          <p className="text-muted-foreground">
            {ios ? (
              <>
                <Share className="mr-1 inline h-4 w-4 align-[-3px]" aria-hidden />
                {t("pwa.ios_steps")}
              </>
            ) : (
              t("pwa.install_body")
            )}
          </p>
        </div>
        {!ios && prompt && (
          <Button size="sm" onClick={install}>
            {t("pwa.install_button")}
          </Button>
        )}
        <button
          type="button"
          onClick={dismiss}
          aria-label={t("pwa.dismiss")}
          title={t("pwa.dismiss")}
          className="grid h-8 w-8 shrink-0 place-items-center rounded-lg text-muted-foreground hover:bg-muted hover:text-foreground"
        >
          <X className="h-4 w-4" />
        </button>
      </div>
    </div>
  );
}
