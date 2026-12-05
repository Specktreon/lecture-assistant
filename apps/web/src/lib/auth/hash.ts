/**
 * Supabase email links (verify, reset, invite) land on our pages with the session in the
 * URL fragment: #access_token=…&refresh_token=…&expires_in=…&type=signup. The fragment
 * never reaches a server. Pages read it once, then remove it from the address bar.
 */

export type LinkType = "signup" | "recovery" | "invite" | "magiclink" | "email_change";

export type AuthHash =
  | {
      kind: "session";
      type: LinkType | null;
      tokens: { access_token: string; refresh_token: string; expires_in: number };
    }
  | { kind: "error"; code: string }
  | { kind: "none" };

export function parseAuthHash(hash: string): AuthHash {
  const params = new URLSearchParams(hash.startsWith("#") ? hash.slice(1) : hash);
  const error = params.get("error_code") ?? params.get("error");
  if (error) return { kind: "error", code: error };
  const access = params.get("access_token");
  const refresh = params.get("refresh_token");
  const expiresIn = Number(params.get("expires_in"));
  if (!access || !refresh || !Number.isFinite(expiresIn) || expiresIn <= 0) return { kind: "none" };
  const type = params.get("type");
  const known: LinkType[] = ["signup", "recovery", "invite", "magiclink", "email_change"];
  return {
    kind: "session",
    type: known.includes(type as LinkType) ? (type as LinkType) : null,
    tokens: { access_token: access, refresh_token: refresh, expires_in: expiresIn },
  };
}

/** Remove the fragment (it holds tokens) without adding a history entry. */
export function clearHash(): void {
  const { pathname, search } = window.location;
  window.history.replaceState(window.history.state, "", pathname + search);
}
