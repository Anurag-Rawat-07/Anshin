"use client";

import { createContext, useContext, useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { StatusResponse } from "@/lib/types";

interface StatusCtx {
  status: StatusResponse | null;
  apiDown: boolean;
  refresh: () => void;
}

const Ctx = createContext<StatusCtx>({ status: null, apiDown: false, refresh: () => {} });

/** Polls GET /status every 10 s: key status, service health, chaos flags. */
export function StatusProvider({ children }: { children: React.ReactNode }) {
  const [status, setStatus] = useState<StatusResponse | null>(null);
  const [apiDown, setApiDown] = useState(false);

  const refresh = () =>
    api
      .status()
      .then((s) => {
        setStatus(s);
        setApiDown(false);
      })
      .catch(() => setApiDown(true));

  useEffect(() => {
    refresh();
    const t = setInterval(refresh, 10000);
    return () => clearInterval(t);
  }, []);

  return <Ctx.Provider value={{ status, apiDown, refresh }}>{children}</Ctx.Provider>;
}

export const useStatus = () => useContext(Ctx);
