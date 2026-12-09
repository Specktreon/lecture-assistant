import { describe, expect, it } from "vitest";

import { contentSecurityPolicy, securityHeaders } from "./security-headers";

describe("security headers", () => {
  it("allows only this site, the API and the ingest", () => {
    const csp = contentSecurityPolicy({
      apiBaseUrl: "https://api.example.org/",
      ingestUrl: "wss://ingest.example.org/ws",
      dev: false,
      nonce: "abc",
    });
    expect(csp).toContain("connect-src 'self' https://api.example.org wss://ingest.example.org");
    expect(csp).toContain("media-src 'self' blob: https://api.example.org");
    expect(csp).toContain("frame-ancestors 'none'");
    expect(csp).toContain("object-src 'none'");
    expect(csp).toContain("script-src 'self' 'nonce-abc' 'strict-dynamic';");
    expect(csp).not.toContain("unsafe-eval");
  });

  it("relaxes eval and HSTS only in development", () => {
    const options = { apiBaseUrl: "not a url", nonce: "n" };
    expect(contentSecurityPolicy({ ...options, dev: true })).toContain("'unsafe-eval'");
    expect(contentSecurityPolicy({ ...options, dev: false })).toContain("connect-src 'self';");
    const dev = securityHeaders({ dev: true });
    expect(dev.some((h) => h.key === "Strict-Transport-Security")).toBe(false);
    const prod = securityHeaders({ dev: false });
    expect(prod.map((h) => h.key)).toEqual([
      "X-Content-Type-Options",
      "X-Frame-Options",
      "Referrer-Policy",
      "Permissions-Policy",
      "Strict-Transport-Security",
    ]);
  });
});
