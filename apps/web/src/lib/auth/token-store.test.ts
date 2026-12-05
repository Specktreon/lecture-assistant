import { describe, expect, it, vi } from "vitest";

import { createLocalStorageStore, createMemoryStore, sessionFromTokens } from "./token-store";

const tokens = { access_token: "a", refresh_token: "r", expires_in: 3600 };

describe("token store", () => {
  it("computes the expiry from expires_in", () => {
    expect(sessionFromTokens(tokens, 1000).expiresAt).toBe(1000 + 3_600_000);
  });

  it("memory store notifies subscribers", () => {
    const store = createMemoryStore();
    const listener = vi.fn();
    store.subscribe(listener);
    store.set(sessionFromTokens(tokens));
    expect(store.get()?.accessToken).toBe("a");
    expect(listener).toHaveBeenCalledOnce();
  });

  it("local storage store persists, returns a stable object and clears", () => {
    localStorage.clear();
    const store = createLocalStorageStore();
    store.set(sessionFromTokens(tokens));
    expect(createLocalStorageStore().get()?.refreshToken).toBe("r");
    expect(store.get()).toBe(store.get());
    store.set(null);
    expect(store.get()).toBeNull();
    expect(localStorage.length).toBe(0);
  });

  it("ignores corrupt stored values", () => {
    localStorage.setItem("lecture-assistant.session", "{not json");
    expect(createLocalStorageStore().get()).toBeNull();
    localStorage.setItem("lecture-assistant.session", JSON.stringify({ accessToken: 1 }));
    expect(createLocalStorageStore().get()).toBeNull();
    localStorage.clear();
  });
});
