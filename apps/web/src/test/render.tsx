import type { ApiClient } from "@lecture-assistant/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, type RenderOptions } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import type { ReactElement } from "react";

import { AuthProvider } from "@/lib/auth/session";
import type { TokenStore } from "@/lib/auth/token-store";

import en from "../../messages/en.json";

interface Options extends RenderOptions {
  /** Wrap in AuthProvider with these injected parts (no real network, no localStorage). */
  auth?: { store: TokenStore; client: ApiClient; plain?: ApiClient };
}

/** Render with the same providers the app uses: messages (EN) and a fresh query client. */
export function renderWithProviders(ui: ReactElement, { auth, ...options }: Options = {}) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const content = auth ? (
    <AuthProvider store={auth.store} client={auth.client} plain={auth.plain ?? auth.client}>
      {ui}
    </AuthProvider>
  ) : (
    ui
  );
  return render(
    <NextIntlClientProvider locale="en" messages={en} timeZone="UTC">
      <QueryClientProvider client={queryClient}>{content}</QueryClientProvider>
    </NextIntlClientProvider>,
    options,
  );
}
