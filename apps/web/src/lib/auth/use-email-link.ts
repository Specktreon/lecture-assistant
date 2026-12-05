"use client";

import { useEffect, useState } from "react";

import { clearHash, parseAuthHash, type AuthHash } from "./hash";

export interface EmailLink {
  hash: AuthHash;
  query: URLSearchParams;
}

/**
 * Read the session a Supabase email link put in the URL fragment, once, then strip the
 * fragment from the address bar so tokens do not linger in history. `undefined` until
 * the browser has run (server render and first client render match).
 */
export function useEmailLink(): EmailLink | undefined {
  const [link, setLink] = useState<EmailLink>();
  useEffect(() => {
    const parsed = parseAuthHash(window.location.hash);
    const query = new URLSearchParams(window.location.search);
    if (window.location.hash) clearHash();
    // Reading browser-only state after mount is what this effect is for.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setLink({ hash: parsed, query });
  }, []);
  return link;
}
