import type { Metadata } from "next";
import { Noto_Sans, Noto_Sans_Devanagari, Noto_Sans_Kannada } from "next/font/google";
import "./globals.css";
import { LangProvider } from "@/components/LangProvider";
import { StatusProvider } from "@/components/StatusProvider";

// Self-hosted at build time by Next (no runtime request to Google). Kannada and
// Devanagari glyphs render the same on every machine, with or without system fonts.
const latin = Noto_Sans({ subsets: ["latin"], variable: "--font-latin", display: "swap" });
const kannada = Noto_Sans_Kannada({
  subsets: ["kannada"],
  variable: "--font-kannada",
  display: "swap",
});
const devanagari = Noto_Sans_Devanagari({
  subsets: ["devanagari"],
  variable: "--font-devanagari",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Anshin · Hospital front desk",
  description: "Multilingual (Kannada, Hindi, English) AI voice receptionist for hospitals.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${latin.variable} ${kannada.variable} ${devanagari.variable}`}>
      <body>
        <StatusProvider>
          <LangProvider>{children}</LangProvider>
        </StatusProvider>
      </body>
    </html>
  );
}
