"use client";

import { useSyncExternalStore } from "react";

const KEY = "hireagent.reviewer";
const listeners = new Set<() => void>();

export function setReviewer(name: string) {
  localStorage.setItem(KEY, name);
  listeners.forEach((l) => l());
}

export function useReviewer(): string {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    () => localStorage.getItem(KEY) ?? "",
    () => "",
  );
}
