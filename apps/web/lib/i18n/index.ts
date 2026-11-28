"use client";

import { createContext, useContext } from "react";
import en from "./en.json";
import hi from "./hi.json";
import kn from "./kn.json";
import type { Lang } from "../types";

export const dictionaries = { en, kn, hi } as const;
export type MessageKey = keyof typeof en;

export function translate(lang: Lang, key: MessageKey, vars: Record<string, string | number> = {}) {
  const template: string = dictionaries[lang]?.[key] ?? en[key] ?? key;
  return template.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? `{${k}}`));
}

export const LangContext = createContext<{ lang: Lang; setLang: (l: Lang) => void }>({
  lang: "kn",
  setLang: () => {},
});

export function useT() {
  const { lang } = useContext(LangContext);
  return (key: MessageKey, vars?: Record<string, string | number>) => translate(lang, key, vars);
}
