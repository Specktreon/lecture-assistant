import { useTranslations } from "next-intl";

import { ApiStatus } from "@/components/api-status";
import { LanguageSwitch } from "@/components/language-switch";
import { MobileNav } from "@/components/mobile-nav";
import { Sidebar } from "@/components/sidebar";
import { ThemeToggle } from "@/components/theme-toggle";
import type { Role } from "@/lib/navigation";

export function AppShell({
  roles,
  userMenu,
  children,
}: {
  roles: readonly Role[];
  userMenu?: React.ReactNode;
  children: React.ReactNode;
}) {
  const t = useTranslations("app");

  return (
    <div className="flex min-h-screen flex-col">
      <a
        href="#main-content"
        className="sr-only z-50 rounded-md bg-primary px-4 py-2 text-primary-foreground focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
      >
        {t("skipToContent")}
      </a>
      <header className="relative flex h-14 items-center justify-between gap-2 border-b px-4">
        <div className="flex min-w-0 items-center gap-1">
          <MobileNav roles={roles} />
          <span className="truncate font-semibold">{t("name")}</span>
        </div>
        <div className="flex shrink-0 items-center gap-2 sm:gap-4">
          <ApiStatus />
          <LanguageSwitch />
          <ThemeToggle />
          {userMenu}
        </div>
      </header>
      <div className="flex flex-1">
        <aside className="hidden w-60 shrink-0 border-r bg-sidebar text-sidebar-foreground md:block">
          <Sidebar roles={roles} />
        </aside>
        {/* min-w-0: wide tables scroll inside their own box instead of the page. */}
        <main
          id="main-content"
          tabIndex={-1}
          className="min-w-0 flex-1 p-4 focus:outline-none sm:p-6"
        >
          {children}
        </main>
      </div>
    </div>
  );
}
