"use client";

import { OfflineNotice } from "@/components/patient/OfflineNotice";
import { PhoneFrame } from "@/components/patient/ui";

/**
 * The offline page of the patient app (task C-02). The service worker caches it at install
 * and shows it when a page cannot load and no cached copy of the app exists.
 */
export default function PatientOfflinePage() {
  return (
    <main className="mx-auto max-w-7xl px-4 py-6 [@media(display-mode:standalone)]:py-0 [[data-standalone]_&]:py-0">
      <div className="flex flex-col items-center">
        <PhoneFrame>
          <OfflineNotice onRetry={() => window.location.assign("/patient")} />
        </PhoneFrame>
      </div>
    </main>
  );
}
