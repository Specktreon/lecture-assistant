import { describe, expect, it } from "vitest";

import { loginPath, safeReturnPath } from "./return-to";

describe("safeReturnPath", () => {
  it("keeps same-site paths", () => {
    expect(safeReturnPath("/join/ABCD2345")).toBe("/join/ABCD2345");
    expect(safeReturnPath("/l/tok?x=1")).toBe("/l/tok?x=1");
  });

  it.each([null, "", "https://evil.example", "//evil.example", "/\\evil.example", "join"])(
    "falls back to home for %s",
    (value) => expect(safeReturnPath(value)).toBe("/"),
  );
});

describe("loginPath", () => {
  it("adds next only when there is somewhere to return to", () => {
    expect(loginPath("/")).toBe("/login");
    expect(loginPath("/l/abc")).toBe("/login?next=%2Fl%2Fabc");
  });
});
