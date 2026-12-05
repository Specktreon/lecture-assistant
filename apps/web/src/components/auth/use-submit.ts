"use client";

import { useState } from "react";

import { errorKey, type ErrorKey } from "@/lib/errors";

/** Form submit state: pending flag, error message key, and a wrapper that catches
 * network failures. `run` returns the API error body (or undefined on success). */
export function useSubmit() {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<ErrorKey | null>(null);

  async function run(action: () => Promise<unknown>): Promise<boolean> {
    setPending(true);
    setError(null);
    try {
      const failure = await action();
      if (failure !== undefined) {
        setError(errorKey(failure));
        return false;
      }
      return true;
    } catch (caught) {
      setError(errorKey(caught));
      return false;
    } finally {
      setPending(false);
    }
  }

  return { pending, error, setError, run };
}
