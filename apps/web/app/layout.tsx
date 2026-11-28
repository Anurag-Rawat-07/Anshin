import type { Metadata } from "next";
import "./globals.css";
import { LangProvider } from "@/components/LangProvider";
import { StatusProvider } from "@/components/StatusProvider";

export const metadata: Metadata = {
  title: "Anshin · AI receptionist",
  description: "Multilingual (Kannada, Hindi, English) AI voice receptionist for hospitals.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <StatusProvider>
          <LangProvider>{children}</LangProvider>
        </StatusProvider>
      </body>
    </html>
  );
}
