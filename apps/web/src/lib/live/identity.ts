/**
 * Partitions local UI state only. The API still verifies tokens and authorizes every
 * stream; unverified claims must never grant roles, membership, or other access.
 */
export function liveAccountKey(accessToken: string): string {
  try {
    const parts = accessToken.split(".");
    const payload = parts[1];
    if (parts.length !== 3 || !payload) throw new Error("Not a JWT");
    const base64 = payload.replace(/-/g, "+").replace(/_/g, "/");
    const bytes = Uint8Array.from(atob(base64), (char) => char.charCodeAt(0));
    const claims: unknown = JSON.parse(new TextDecoder().decode(bytes));
    if (
      typeof claims === "object" &&
      claims !== null &&
      "sub" in claims &&
      typeof claims.sub === "string" &&
      claims.sub.length > 0
    ) {
      return `subject:${claims.sub}`;
    }
  } catch {
    // Opaque or malformed tokens still get an isolated UI state boundary.
  }
  return `token:${accessToken}`;
}
