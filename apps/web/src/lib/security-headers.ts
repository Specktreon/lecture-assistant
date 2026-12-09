/**
 * HTTP security headers for every page (Milestone K security review).
 *
 * The browser talks to the API (REST, SSE, audio) and to the ingest WebSocket, so
 * those origins are allowed explicitly; everything else is same-origin. Scripts run
 * only with the per-request nonce set by `src/proxy.ts` (Next.js adds it to its own
 * scripts; next-themes gets it as a prop), because session tokens live in
 * localStorage (ADR 0012) and an injected script must not run.
 */
export interface HeaderOptions {
  apiBaseUrl: string;
  ingestUrl?: string;
  dev: boolean;
}

export interface CspOptions extends HeaderOptions {
  nonce: string;
}

function origin(url: string | undefined): string | null {
  if (!url) return null;
  try {
    return new URL(url).origin;
  } catch {
    return null;
  }
}

export function contentSecurityPolicy({ apiBaseUrl, ingestUrl, dev, nonce }: CspOptions): string {
  const api = origin(apiBaseUrl);
  const ingest = origin(ingestUrl);
  const connect = ["'self'", api, ingest].filter(Boolean).join(" ");
  const directives: Record<string, string> = {
    "default-src": "'self'",
    // React needs eval in development only (call stacks); never in production.
    "script-src": `'self' 'nonce-${nonce}' 'strict-dynamic'${dev ? " 'unsafe-eval'" : ""}`,
    "style-src": "'self' 'unsafe-inline'",
    "img-src": "'self' data: blob:",
    "font-src": "'self' data:",
    "media-src": ["'self'", "blob:", api].filter(Boolean).join(" "),
    "connect-src": connect,
    "worker-src": "'self' blob:",
    "object-src": "'none'",
    "base-uri": "'self'",
    "form-action": "'self'",
    "frame-ancestors": "'none'",
  };
  return Object.entries(directives)
    .map(([name, value]) => `${name} ${value}`)
    .join("; ");
}

/** Static headers for every response; the CSP is per request (see `src/proxy.ts`). */
export function securityHeaders({ dev }: { dev: boolean }): { key: string; value: string }[] {
  const headers = [
    { key: "X-Content-Type-Options", value: "nosniff" },
    { key: "X-Frame-Options", value: "DENY" },
    // Lecture links carry an invite token in the path: never send it to other sites.
    { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
    // The recorder needs the microphone; nothing needs the camera or location.
    {
      key: "Permissions-Policy",
      value: "camera=(), microphone=(self), geolocation=(), payment=(), usb=()",
    },
  ];
  if (!dev) {
    headers.push({
      key: "Strict-Transport-Security",
      value: "max-age=31536000; includeSubDomains",
    });
  }
  return headers;
}
