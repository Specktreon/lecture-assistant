/**
 * Where the session tokens live: localStorage, behind a tiny external store so React
 * components re-render on sign-in/out (also across tabs via the `storage` event).
 *
 * Tokens in localStorage are readable by scripts on our origin; ADR 0012 explains the
 * trade-off (bearer tokens, no cookies, strict CSP later).
 */

export interface Session {
  accessToken: string;
  refreshToken: string;
  /** Epoch milliseconds when the access token expires. */
  expiresAt: number;
}

export interface TokenStore {
  get(): Session | null;
  set(session: Session | null): void;
  subscribe(listener: () => void): () => void;
}

const STORAGE_KEY = "lecture-assistant.session";

function isSession(value: unknown): value is Session {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  return (
    typeof v.accessToken === "string" &&
    typeof v.refreshToken === "string" &&
    typeof v.expiresAt === "number"
  );
}

export function sessionFromTokens(
  tokens: { access_token: string; refresh_token: string; expires_in: number },
  now = Date.now(),
): Session {
  return {
    accessToken: tokens.access_token,
    refreshToken: tokens.refresh_token,
    expiresAt: now + tokens.expires_in * 1000,
  };
}

/** In-memory store: tests and pages that must not persist (password reset). */
export function createMemoryStore(initial: Session | null = null): TokenStore {
  let current = initial;
  const listeners = new Set<() => void>();
  return {
    get: () => current,
    set(session) {
      current = session;
      listeners.forEach((l) => l());
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}

export function createLocalStorageStore(storage: Storage = window.localStorage): TokenStore {
  const listeners = new Set<() => void>();
  // Cache the parsed value so `get` returns a stable object (useSyncExternalStore).
  let raw: string | null = storage.getItem(STORAGE_KEY);
  let parsed: Session | null = parse(raw);

  function parse(text: string | null): Session | null {
    if (!text) return null;
    try {
      const value: unknown = JSON.parse(text);
      return isSession(value) ? value : null;
    } catch {
      return null;
    }
  }

  function refresh() {
    const next = storage.getItem(STORAGE_KEY);
    if (next !== raw) {
      raw = next;
      parsed = parse(next);
    }
  }

  window.addEventListener("storage", (event) => {
    if (event.key === STORAGE_KEY) {
      refresh();
      listeners.forEach((l) => l());
    }
  });

  return {
    get() {
      refresh();
      return parsed;
    },
    set(session) {
      if (session) storage.setItem(STORAGE_KEY, JSON.stringify(session));
      else storage.removeItem(STORAGE_KEY);
      refresh();
      listeners.forEach((l) => l());
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}
