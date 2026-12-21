"use client";

import { useSyncExternalStore } from "react";

const noop = () => () => {};

/** False while React hydrates server HTML, true after. Data that may already be in the
 * client cache at hydration time (the alert poll starts before the sidebar hydrates) must
 * wait for this, or the first client render would differ from the server HTML. */
export function useHydrated(): boolean {
  return useSyncExternalStore(
    noop,
    () => true,
    () => false,
  );
}
