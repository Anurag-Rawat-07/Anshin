"use client";

import { useEffect, useRef, useState } from "react";
import { API_URL } from "./api";
import type { LiveEvent } from "./types";

export const WS_URL = API_URL.replace(/^http/, "ws") + "/ws/dashboard";

/**
 * Subscribe to /ws/dashboard. Reconnects with backoff. `connected` turns false if no
 * heartbeat arrives for 15 s.
 */
export function useLiveEvents(onEvent?: (e: LiveEvent) => void, max = 200) {
  const [events, setEvents] = useState<LiveEvent[]>([]);
  const [connected, setConnected] = useState(false);
  const cb = useRef(onEvent);
  cb.current = onEvent;

  useEffect(() => {
    let ws: WebSocket | null = null;
    let closed = false;
    let retry = 1000;
    let lastBeat = 0;
    let timer: ReturnType<typeof setTimeout>;

    const watchdog = setInterval(() => {
      if (Date.now() - lastBeat > 15000) setConnected(false);
    }, 3000);

    const open = () => {
      ws = new WebSocket(WS_URL);
      ws.onopen = () => {
        retry = 1000;
      };
      ws.onmessage = (m) => {
        const e = JSON.parse(m.data) as LiveEvent;
        if (e.type === "system.heartbeat") {
          lastBeat = Date.now();
          setConnected(true);
          return;
        }
        setEvents((prev) => [...prev.slice(-(max - 1)), e]);
        cb.current?.(e);
      };
      ws.onclose = () => {
        setConnected(false);
        if (!closed) timer = setTimeout(open, (retry = Math.min(retry * 2, 15000)));
      };
    };
    open();
    return () => {
      closed = true;
      clearTimeout(timer);
      clearInterval(watchdog);
      ws?.close();
    };
  }, [max]);

  return { events, connected };
}
