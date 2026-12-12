"use client";

import { CloudOff, Phone, RotateCw } from "lucide-react";
import { LangSwitch } from "@/components/LangSwitch";
import { useT } from "@/lib/i18n";
import { BigButton, IconTile } from "./ui";

/**
 * "You are offline" in the patient's language (task C-02). Shown by the patient page while
 * the phone has no network, and by /patient/offline (the service worker's last fallback).
 * It shows no patient data: nothing from the API is cached.
 */
export function OfflineNotice({ onRetry }: { onRetry?: () => void }) {
  const t = useT();
  return (
    <div className="flex flex-1 flex-col px-6 pb-10 pt-4">
      <div className="flex justify-end">
        <LangSwitch className="border-ios-separator" />
      </div>
      <div className="grid flex-1 place-items-center text-center">
        <div className="flex max-w-xs flex-col items-center gap-3">
          <IconTile icon={CloudOff} t="orange" size="xl" />
          <h1 className="mt-2 text-[24px] font-bold leading-tight text-ios-label">
            {t("pwa.offline_title")}
          </h1>
          <p className="text-[17px] leading-snug text-ios-secondary">{t("pwa.offline_body")}</p>
          <p className="mt-2 flex items-start gap-2 text-left text-[17px] font-medium leading-snug text-ios-label">
            <Phone className="mt-0.5 h-5 w-5 shrink-0 text-ios-green" aria-hidden />
            {t("pwa.offline_urgent")}
          </p>
          {onRetry && (
            <div className="mt-6 w-full">
              <BigButton icon={RotateCw} variant="soft" onClick={onRetry}>
                {t("try_again")}
              </BigButton>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
