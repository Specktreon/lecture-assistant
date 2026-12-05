import { describe, expect, it } from "vitest";

import { fakeApi, ME_STUDENT, problem } from "@/test/fake-api";

import { createAuthedClient } from "./api";
import { createMemoryStore } from "./auth/token-store";

const fresh = () => ({ accessToken: "old", refreshToken: "r1", expiresAt: Date.now() + 3_600_000 });

describe("createAuthedClient", () => {
  it("sends the bearer token", async () => {
    const api = fakeApi({ "GET /api/v1/me": () => ({ body: ME_STUDENT }) });
    const client = createAuthedClient(createMemoryStore(fresh()), {
      baseUrl: "http://api.test",
      fetch: api.fetch,
    });
    const { data } = await client.GET("/api/v1/me");
    expect(data?.email).toBe(ME_STUDENT.email);
    expect(api.calls[0]?.headers.get("Authorization")).toBe("Bearer old");
  });

  it("refreshes once before expiry, even for parallel requests", async () => {
    const api = fakeApi({
      "POST /api/v1/auth/refresh": () => ({
        body: { access_token: "new", refresh_token: "r2", expires_in: 3600, token_type: "bearer" },
      }),
      "GET /api/v1/me": () => ({ body: ME_STUDENT }),
    });
    const store = createMemoryStore({ ...fresh(), expiresAt: Date.now() + 1000 });
    const client = createAuthedClient(store, { baseUrl: "http://api.test", fetch: api.fetch });
    await Promise.all([client.GET("/api/v1/me"), client.GET("/api/v1/me")]);
    expect(api.calls.filter((c) => c.path === "/api/v1/auth/refresh")).toHaveLength(1);
    expect(api.calls.at(-1)?.headers.get("Authorization")).toBe("Bearer new");
    expect(store.get()?.refreshToken).toBe("r2");
  });

  it("signs out when refresh fails or the API answers 401", async () => {
    const api = fakeApi({
      "POST /api/v1/auth/refresh": () => problem("unauthorized", 401),
      "GET /api/v1/me": () => problem("unauthorized", 401),
    });
    const expiring = createMemoryStore({ ...fresh(), expiresAt: Date.now() });
    await createAuthedClient(expiring, { baseUrl: "http://api.test", fetch: api.fetch }).GET(
      "/api/v1/me",
    );
    expect(expiring.get()).toBeNull();

    const valid = createMemoryStore(fresh());
    await createAuthedClient(valid, { baseUrl: "http://api.test", fetch: api.fetch }).GET(
      "/api/v1/me",
    );
    expect(valid.get()).toBeNull();
  });
});
