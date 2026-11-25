/** React hook subscribing to the pure in-memory authStore. */

import { useSyncExternalStore } from "react";
import { type AuthSnapshot, getAuthSnapshot, subscribeAuth } from "./authStore";

export function useAuth(): AuthSnapshot & { isAuthenticated: boolean } {
  const snapshot = useSyncExternalStore(subscribeAuth, getAuthSnapshot, getAuthSnapshot);
  return {
    ...snapshot,
    isAuthenticated: Boolean(snapshot.accessToken && snapshot.user),
  };
}
