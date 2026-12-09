"use client";

import { useState } from "react";

const LANGUAGE_KEY = "lecture-assistant.reading-language";
const ORIGINAL_KEY = "lecture-assistant.hide-original";

function stored(key: string): string | null {
  return typeof window === "undefined" ? null : window.localStorage.getItem(key);
}

/** The student's reading language, remembered on this device; "" means the original. */
export function useReadingLanguage(): [string, (code: string) => void] {
  // Only rendered after sign-in, in the browser.
  const [code, setCode] = useState(() => stored(LANGUAGE_KEY) ?? "");
  return [
    code,
    (next: string) => {
      setCode(next);
      if (next) window.localStorage.setItem(LANGUAGE_KEY, next);
      else window.localStorage.removeItem(LANGUAGE_KEY);
    },
  ];
}

export function useHideOriginal(): [boolean, (hide: boolean) => void] {
  const [hide, setHide] = useState(() => stored(ORIGINAL_KEY) === "1");
  return [
    hide,
    (next: boolean) => {
      setHide(next);
      if (next) window.localStorage.setItem(ORIGINAL_KEY, "1");
      else window.localStorage.removeItem(ORIGINAL_KEY);
    },
  ];
}
