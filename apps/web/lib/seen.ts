"use client";

import { useSyncExternalStore } from "react";

// Alert ids the reviewer has already dismissed, kept in this browser only.
const KEY = "hireagent.seen-alerts";
const listeners = new Set<() => void>();

function read(): string {
  return localStorage.getItem(KEY) ?? "[]";
}

export function markSeen(ids: string[]) {
  const seen = new Set<string>(JSON.parse(read()) as string[]);
  ids.forEach((id) => seen.add(id));
  localStorage.setItem(KEY, JSON.stringify([...seen].slice(-500)));
  listeners.forEach((l) => l());
}

export function useSeen(): Set<string> | null {
  const raw = useSyncExternalStore(
    (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    read,
    () => null,
  );
  return raw == null ? null : new Set<string>(JSON.parse(raw) as string[]);
}
