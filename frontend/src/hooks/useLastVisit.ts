import { useState } from "react";

const KEY = "jobfinder:lastVisit";

function read(): Date | null {
  try {
    const raw = localStorage.getItem(KEY);
    return raw ? new Date(raw) : null;
  } catch {
    return null;
  }
}

function write(date: Date): void {
  try {
    localStorage.setItem(KEY, date.toISOString());
  } catch {
    // Storage unavailable (private mode): "new" markers just won't persist.
  }
}

/**
 * The previous visit's time, read once per page load, then replaced with now.
 * Jobs first seen after it count as "new since last visit".
 */
export function useLastVisit(): Date | null {
  const [previous] = useState(() => {
    const value = read();
    write(new Date());
    return value;
  });
  return previous;
}
