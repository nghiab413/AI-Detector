/**
 * Pure in-memory authentication store.
 * Access tokens NEVER touch localStorage, sessionStorage, or JS-writable cookies.
 */

import type { AuthTokenResponse, UserPublic } from "../schemas/api";

const CSRF_COOKIE_NAME = "csrf_token";

export interface AuthSnapshot {
  accessToken: string | null;
  csrfToken: string | null;
  user: UserPublic | null;
  initialized: boolean;
}

type Listener = () => void;

let state: AuthSnapshot = {
  accessToken: null,
  csrfToken: null,
  user: null,
  initialized: false,
};

const listeners = new Set<Listener>();

function emit(): void {
  for (const listener of listeners) {
    listener();
  }
}

export function subscribeAuth(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function getAuthSnapshot(): AuthSnapshot {
  return state;
}

export function getAccessToken(): string | null {
  return state.accessToken;
}

export function readCsrfCookie(): string | null {
  if (typeof document === "undefined" || !document.cookie) {
    return null;
  }
  const cookies = document.cookie.split(";");
  for (const raw of cookies) {
    const [rawName, ...rest] = raw.trim().split("=");
    if (rawName === CSRF_COOKIE_NAME) {
      const value = rest.join("=");
      return value ? decodeURIComponent(value) : null;
    }
  }
  return null;
}

export function getCsrfToken(): string | null {
  return state.csrfToken ?? readCsrfCookie();
}

export function setAuthSession(payload: AuthTokenResponse): void {
  state = {
    accessToken: payload.access_token,
    csrfToken: payload.csrf_token,
    user: payload.user,
    initialized: true,
  };
  emit();
}

export function updateAuthUser(user: UserPublic): void {
  state = {
    ...state,
    user,
    initialized: true,
  };
  emit();
}

export function clearAuthSession(): void {
  state = {
    accessToken: null,
    csrfToken: null,
    user: null,
    initialized: true,
  };
  emit();
}

export function markAuthInitialized(): void {
  if (!state.initialized) {
    state = { ...state, initialized: true };
    emit();
  }
}

/** Test-only helper to reset module memory cleanly between specs. */
export function resetAuthStoreForTests(): void {
  state = {
    accessToken: null,
    csrfToken: null,
    user: null,
    initialized: false,
  };
  emit();
}
