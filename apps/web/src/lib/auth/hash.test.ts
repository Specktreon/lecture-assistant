import { describe, expect, it } from "vitest";

import { clearHash, parseAuthHash } from "./hash";

describe("parseAuthHash", () => {
  it("reads a session from a Supabase link", () => {
    expect(parseAuthHash("#access_token=a&refresh_token=r&expires_in=3600&type=recovery")).toEqual({
      kind: "session",
      type: "recovery",
      tokens: { access_token: "a", refresh_token: "r", expires_in: 3600 },
    });
  });

  it("reports link errors", () => {
    expect(parseAuthHash("#error=access_denied&error_code=otp_expired")).toEqual({
      kind: "error",
      code: "otp_expired",
    });
  });

  it("rejects incomplete fragments", () => {
    expect(parseAuthHash("")).toEqual({ kind: "none" });
    expect(parseAuthHash("#access_token=a&expires_in=10")).toEqual({ kind: "none" });
    expect(parseAuthHash("#access_token=a&refresh_token=r&expires_in=-1")).toEqual({
      kind: "none",
    });
  });

  it("clears the fragment and keeps the query", () => {
    window.history.replaceState(null, "", "/accept-invite?token=t#access_token=secret");
    clearHash();
    expect(window.location.hash).toBe("");
    expect(window.location.search).toBe("?token=t");
  });
});
