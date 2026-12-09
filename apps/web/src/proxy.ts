import { type NextRequest, NextResponse } from "next/server";

import { contentSecurityPolicy } from "@/lib/security-headers";

/**
 * A fresh script nonce and content security policy for every page request. Next.js
 * reads the nonce from the request's CSP header and adds it to its own scripts; the
 * root layout passes it to next-themes.
 */
export function proxy(request: NextRequest) {
  const nonce = btoa(crypto.randomUUID());
  const csp = contentSecurityPolicy({
    apiBaseUrl: process.env.NEXT_PUBLIC_API_BASE_URL ?? "",
    ingestUrl: process.env.INGEST_PUBLIC_URL,
    dev: process.env.NODE_ENV !== "production",
    nonce,
  });
  const headers = new Headers(request.headers);
  headers.set("x-nonce", nonce);
  headers.set("Content-Security-Policy", csp);
  const response = NextResponse.next({ request: { headers } });
  response.headers.set("Content-Security-Policy", csp);
  return response;
}

export const config = {
  matcher: [
    {
      source: "/((?!_next/static|_next/image|favicon.ico|recorder-worklet.js).*)",
      missing: [
        { type: "header", key: "next-router-prefetch" },
        { type: "header", key: "purpose", value: "prefetch" },
      ],
    },
  ],
};
