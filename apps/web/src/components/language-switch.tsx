"use client";

import { useLocale, useTranslations } from "next-intl";
import { useRouter } from "next/navigation";
import { useTransition } from "react";

import { Button } from "@/components/ui/button";
import { localeCookieName, type Locale } from "@/i18n/config";

const OTHER: Record<Locale, Locale> = { en: "fr", fr: "en" };

/** Switches the interface between English and French; the choice is kept in a cookie. */
export function LanguageSwitch() {
  const t = useTranslations("language");
  const locale = useLocale() as Locale;
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const next = OTHER[locale] ?? "en";

  return (
    <Button
      variant="ghost"
      size="icon"
      aria-label={t("switchTo")}
      title={t("switchTo")}
      disabled={pending}
      onClick={() => {
        document.cookie = `${localeCookieName}=${next}; path=/; max-age=31536000; samesite=lax`;
        startTransition(() => router.refresh());
      }}
    >
      <span aria-hidden="true" className="text-xs font-semibold uppercase">
        {next}
      </span>
    </Button>
  );
}
