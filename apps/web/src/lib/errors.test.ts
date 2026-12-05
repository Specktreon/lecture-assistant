import { describe, expect, it } from "vitest";

import { errorKey } from "./errors";

describe("errorKey", () => {
  it("maps known problem codes to message keys", () => {
    expect(errorKey({ type: "urn:lecture-assistant:problem:invalid-credentials" })).toBe(
      "invalidCredentials",
    );
    expect(errorKey({ type: "urn:lecture-assistant:problem:self-lockout" })).toBe("selfLockout");
  });

  it("falls back to generic and detects network failures", () => {
    expect(errorKey({ type: "urn:lecture-assistant:problem:something-new" })).toBe("generic");
    expect(errorKey({ status: 500 })).toBe("generic");
    expect(errorKey(undefined)).toBe("generic");
    expect(errorKey(new TypeError("Failed to fetch"))).toBe("network");
  });
});
