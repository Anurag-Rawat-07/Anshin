import type { Metadata, Viewport } from "next";
import { AppHeader } from "@/components/AppHeader";
import { PwaSetup } from "@/components/patient/Pwa";
import { CATCH_INSTALL_PROMPT, HIDE_INSTALLED } from "@/components/patient/pwaShared";

/**
 * The patient app is an installable PWA (task C-02). Only this layout links the manifest
 * and registers the service worker (scope /patient), so the dashboard and the other pages
 * have neither. In the browser the staff navbar stays, so the demo can always go back;
 * installed (display-mode: standalone) it is hidden and the app fills the screen.
 */
export const metadata: Metadata = {
  manifest: "/patient.webmanifest",
  appleWebApp: { capable: true, title: "Anshin", statusBarStyle: "default" },
  icons: {
    icon: { url: "/icon.svg", type: "image/svg+xml" },
    apple: "/icons/apple-touch-icon.png",
  },
};

export const viewport: Viewport = { themeColor: "#F2F2F7" };

export default function PatientLayout({ children }: { children: React.ReactNode }) {
  return (
    <>
      <script dangerouslySetInnerHTML={{ __html: CATCH_INSTALL_PROMPT }} />
      <div className={`contents ${HIDE_INSTALLED}`}>
        <AppHeader />
      </div>
      <PwaSetup />
      {children}
    </>
  );
}
