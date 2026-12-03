/**
 * Typed client for the Lecture Assistant API.
 *
 * `schema.d.ts` is generated from the FastAPI OpenAPI schema by `make gen-client`.
 * Never edit it by hand, and never call our API with a hand-written fetch.
 */
import createClient, { type ClientOptions } from "openapi-fetch";

import type { components, paths } from "./schema";

export type { components, paths };

export type HealthResponse = components["schemas"]["HealthResponse"];

export function createApiClient(baseUrl: string, options: Omit<ClientOptions, "baseUrl"> = {}) {
  return createClient<paths>({ ...options, baseUrl });
}

export type ApiClient = ReturnType<typeof createApiClient>;
