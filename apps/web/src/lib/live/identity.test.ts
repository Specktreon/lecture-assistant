import { describe, expect, it } from "vitest";
import { liveAccountKey } from "./identity";

const jwt = (claims: unknown) =>
  `header.${btoa(JSON.stringify(claims)).replace(/=/g, "").replace(/\+/g, "-").replace(/\//g, "_")}.signature`;

describe("live UI identity", () => {
  it("uses only the subject to retain UI state across token rotation", () => {
    expect(liveAccountKey(jwt({ sub: "user-a", exp: 1, roles: ["student"] }))).toBe(
      liveAccountKey(jwt({ sub: "user-a", exp: 2, roles: ["admin"] })),
    );
    expect(liveAccountKey(jwt({ sub: "user-b" }))).not.toBe(liveAccountKey(jwt({ sub: "user-a" })));
  });
  it("partitions opaque, malformed, missing-subject and invalid-subject tokens by their full value", () => {
    for (const token of ["opaque", "bad.%.token", jwt({}), jwt({ sub: null }), jwt({ sub: "" })])
      expect(liveAccountKey(token)).toBe(`token:${token}`);
    expect(liveAccountKey("opaque-a")).not.toBe(liveAccountKey("opaque-b"));
  });
});
