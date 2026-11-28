"use client";

import { useEffect, useState } from "react";
import { LangContext } from "@/lib/i18n";
import type { Lang } from "@/lib/types";

export function LangProvider({
  children,
  initial = "kn",
}: {
  children: React.ReactNode;
  initial?: Lang;
}) {
  const [lang, setLangState] = useState<Lang>(initial);
  useEffect(() => {
    const saved = localStorage.getItem("anshin.lang") as Lang | null;
    if (saved === "kn" || saved === "hi" || saved === "en") setLangState(saved);
  }, []);
  const setLang = (l: Lang) => {
    setLangState(l);
    localStorage.setItem("anshin.lang", l);
  };
  return <LangContext.Provider value={{ lang, setLang }}>{children}</LangContext.Provider>;
}
