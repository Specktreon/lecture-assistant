import { createApiClient, type ApiClient } from "@lecture-assistant/api-client";

import { sessionFromTokens, type TokenStore } from "./auth/token-store";
import { env } from "./env";

/** Refresh this long before expiry, so requests never race the deadline. */
const REFRESH_MARGIN_MS = 60_000;

/** Unauthenticated client: health check and auth endpoints. */
export const api = createApiClient(env.apiBaseUrl);

/**
 * The client every signed-in screen uses. It adds the bearer token, refreshes it shortly
 * before it expires (one refresh at a time), and signs out when the API answers 401.
 */
export function createAuthedClient(
  store: TokenStore,
  options: { baseUrl?: string; fetch?: typeof fetch } = {},
): ApiClient {
  const baseUrl = options.baseUrl ?? env.apiBaseUrl;
  const plain = createApiClient(baseUrl, { fetch: options.fetch });
  const client = createApiClient(baseUrl, { fetch: options.fetch });
  let refreshing: Promise<string | null> | null = null;

  async function refresh(refreshToken: string): Promise<string | null> {
    const { data } = await plain.POST("/api/v1/auth/refresh", {
      body: { refresh_token: refreshToken },
    });
    if (!data) {
      store.set(null);
      return null;
    }
    const session = sessionFromTokens(data);
    store.set(session);
    return session.accessToken;
  }

  async function accessToken(): Promise<string | null> {
    const session = store.get();
    if (!session) return null;
    if (session.expiresAt - Date.now() > REFRESH_MARGIN_MS) return session.accessToken;
    refreshing ??= refresh(session.refreshToken).finally(() => {
      refreshing = null;
    });
    return refreshing;
  }

  client.use({
    async onRequest({ request }) {
      const token = await accessToken();
      if (token) request.headers.set("Authorization", `Bearer ${token}`);
      return request;
    },
    onResponse({ response }) {
      if (response.status === 401) store.set(null);
      return response;
    },
  });
  return client;
}
