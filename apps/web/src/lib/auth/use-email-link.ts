"use client";

import { useEffect, useState } from "react";

import { clearHash, parseAuthHash, type AuthHash } from "./hash";

export interface EmailLink {
  hash: AuthHash;
  query: URLSearchParams;
}

/**
 * The link read by the effect that just ran. React StrictMode (dev) runs effects twice; the
 * second run must reuse what the first one read, because the first one already removed the
 * fragment. Cleared on the next task so a later visit never sees an old session.
 */
let justRead: EmailLink | null = null;

/**
 * Read the session a Supabase email link put in the URL fragment, once, then strip the
 * fragment from the address bar so tokens do not linger in history. `undefined` until
 * the browser has run (server render and first client render match).
 */
export function useEmailLink(): EmailLink | undefined {
  const [link, setLink] = useState<EmailLink>();
  useEffect(() => {
    let read = justRead;
    if (!read || window.location.hash) {
      read = {
        hash: parseAuthHash(window.location.hash),
        query: new URLSearchParams(window.location.search),
      };
      if (window.location.hash) clearHash();
      justRead = read;
      setTimeout(() => {
        justRead = null;
      }, 0);
    }
    // Reading browser-only state after mount is what this effect is for.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setLink(read);
  }, []);
  return link;
}
