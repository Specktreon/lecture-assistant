import { createApiClient, type ApiClient } from "@lecture-assistant/api-client";

export interface Call {
  method: string;
  path: string;
  headers: Headers;
  body: unknown;
}

type Handler = (call: Call) => { status?: number; body?: unknown } | undefined;

const PROBLEM = "urn:lecture-assistant:problem:";

export function problem(code: string, status: number) {
  return { status, body: { type: `${PROBLEM}${code}`, title: code, status } };
}

/**
 * An API client backed by an in-memory router, so tests inject it instead of mocking
 * fetch. Handlers are keyed "METHOD /path"; unmatched requests answer 404.
 */
export function fakeApi(routes: Record<string, Handler> = {}) {
  const calls: Call[] = [];
  const fetchImpl: typeof fetch = async (input) => {
    const request = input as Request;
    const url = new URL(request.url);
    const bytes = await request.arrayBuffer();
    const json = (request.headers.get("content-type") ?? "").includes("json");
    const text = json ? new TextDecoder().decode(bytes) : "";
    const call: Call = {
      method: request.method,
      path: url.pathname + url.search,
      headers: request.headers,
      // Binary bodies (audio, PDF) are kept as bytes.
      body: text ? (JSON.parse(text) as unknown) : bytes.byteLength ? bytes : undefined,
    };
    calls.push(call);
    const handler = routes[`${request.method} ${url.pathname}`];
    const result = handler?.(call) ?? problem("not-found", 404);
    const status = result.status ?? 200;
    if (status === 204) return new Response(null, { status });
    return new Response(JSON.stringify(result.body ?? {}), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  };
  const client: ApiClient = createApiClient("http://api.test", { fetch: fetchImpl });
  return { client, calls, fetch: fetchImpl, routes };
}

export const ME_STUDENT = {
  id: "00000000-0000-4000-8000-000000000001",
  email: "student@example.com",
  full_name: "Sam Student",
  preferred_language: "en",
  roles: ["student"],
  created_at: "2026-12-01T10:00:00Z",
} as const;

export const ME_ADMIN = {
  ...ME_STUDENT,
  id: "00000000-0000-4000-8000-000000000002",
  email: "admin@example.com",
  full_name: "Ada Admin",
  roles: ["admin"],
} as const;
