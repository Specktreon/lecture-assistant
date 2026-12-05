"use client";

import type { ApiClient, MeResponse, Role } from "@lecture-assistant/api-client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useMemo, useState, useSyncExternalStore } from "react";

import { api as plainApi, createAuthedClient } from "@/lib/api";

import {
  createLocalStorageStore,
  sessionFromTokens,
  type Session,
  type TokenStore,
} from "./token-store";

interface AuthContextValue {
  /** undefined while the browser store has not been read yet (server render). */
  session: Session | null | undefined;
  client: ApiClient;
  plain: ApiClient;
  store: TokenStore;
  signIn(tokens: { access_token: string; refresh_token: string; expires_in: number }): void;
  signOut(): Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

const serverSnapshot = () => undefined;

export function AuthProvider({
  children,
  store: injectedStore,
  client: injectedClient,
  plain = plainApi,
}: {
  children: React.ReactNode;
  store?: TokenStore;
  client?: ApiClient;
  plain?: ApiClient;
}) {
  const queryClient = useQueryClient();
  const [store] = useState<TokenStore>(
    () => injectedStore ?? (typeof window === "undefined" ? nullStore : createLocalStorageStore()),
  );
  const [client] = useState(() => injectedClient ?? createAuthedClient(store));
  const session = useSyncExternalStore(store.subscribe, store.get, serverSnapshot);

  const value = useMemo<AuthContextValue>(
    () => ({
      session,
      client,
      plain,
      store,
      signIn(tokens) {
        queryClient.clear();
        store.set(sessionFromTokens(tokens));
      },
      async signOut() {
        // Best effort: the API ends the app session and revokes the refresh token.
        await client.POST("/api/v1/auth/logout").catch(() => undefined);
        store.set(null);
        queryClient.clear();
      },
    }),
    [session, client, plain, store, queryClient],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

const nullStore: TokenStore = {
  get: () => null,
  set: () => undefined,
  subscribe: () => () => undefined,
};

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside <AuthProvider>");
  return value;
}

/** The signed-in user's profile and roles from GET /me (roles always come from the API). */
export function useMe() {
  const { session, client } = useAuth();
  return useQuery({
    queryKey: ["me"],
    enabled: Boolean(session),
    queryFn: async (): Promise<MeResponse> => {
      const { data, error } = await client.GET("/api/v1/me");
      if (!data) throw Object.assign(new Error("me failed"), { problem: error });
      return data;
    },
  });
}

export function hasRole(me: MeResponse | undefined, role: Role): boolean {
  return Boolean(me?.roles.includes(role));
}
