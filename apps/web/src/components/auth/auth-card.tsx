import { useTranslations } from "next-intl";

import { LanguageSwitch } from "@/components/language-switch";
import { ThemeToggle } from "@/components/theme-toggle";

/** Centered single-column layout for sign-in, sign-up and email-link pages. */
export function AuthCard({ title, children }: { title: string; children: React.ReactNode }) {
  const t = useTranslations("app");
  return (
    <div className="flex min-h-screen flex-col">
      <header className="flex h-14 items-center justify-between border-b px-4">
        <span className="font-semibold">{t("name")}</span>
        <div className="flex items-center gap-2">
          <LanguageSwitch />
          <ThemeToggle />
        </div>
      </header>
      <main id="main-content" className="flex flex-1 items-start justify-center px-4 py-12">
        <div className="w-full max-w-sm rounded-lg border bg-card p-6 text-card-foreground">
          <h1 className="mb-6 text-xl font-semibold">{title}</h1>
          {children}
        </div>
      </main>
    </div>
  );
}
