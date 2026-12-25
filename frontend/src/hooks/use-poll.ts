"use client";

import { useEffect, useState } from "react";

/** Pause or slow polling when the tab is hidden. */
export function usePollInterval(baseMs: number) {
  const [ms, setMs] = useState(baseMs);
  useEffect(() => {
    const apply = () => setMs(document.hidden ? baseMs * 4 : baseMs);
    apply();
    document.addEventListener("visibilitychange", apply);
    return () => document.removeEventListener("visibilitychange", apply);
  }, [baseMs]);
  return ms;
}
