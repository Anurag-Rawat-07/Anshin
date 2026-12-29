"use client";

import { useEffect, useRef, useState } from "react";
import { api } from "./api";

/** The current time, refreshed every `ms` (for live timers and "updated 5s ago"). */
export function useNow(ms = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(t);
  }, [ms]);
  return now;
}

/**
 * Ids that appeared since the first load, so new rows can be highlighted as they arrive
 * (live data looks live). The first load highlights nothing.
 */
export function useArrivals(ids: string[]): Set<string> {
  const seen = useRef<Set<string> | null>(null);
  const [fresh, setFresh] = useState<Set<string>>(new Set());
  const key = ids.join("|");
  useEffect(() => {
    const list = key ? key.split("|") : [];
    if (seen.current === null) {
      if (list.length) seen.current = new Set(list);
      return;
    }
    const added = list.filter((id) => !seen.current!.has(id));
    list.forEach((id) => seen.current!.add(id));
    if (added.length) {
      setFresh(new Set(added));
      const t = setTimeout(() => setFresh(new Set()), 2600);
      return () => clearTimeout(t);
    }
  }, [key]);
  return fresh;
}

/** The name of a clinic that uploaded its own doctors (/setup), or null for the demo hospital. */
export function useClinicName(): string | null {
  const [name, setName] = useState<string | null>(null);
  useEffect(() => {
    api
      .clinic()
      .then((c) => setName(c.uploaded ? c.name : null))
      .catch(() => {});
  }, []);
  return name;
}
