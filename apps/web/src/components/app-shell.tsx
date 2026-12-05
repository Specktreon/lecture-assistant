import { useTranslations } from "next-intl";

import { ApiStatus } from "@/components/api-status";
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
      <header className="flex h-14 items-center justify-between border-b px-4">
        <span className="font-semibold">{t("name")}</span>
        <div className="flex items-center gap-4">
          <ApiStatus />
          <ThemeToggle />
          {userMenu}
        </div>
      </header>
      <div className="flex flex-1">
        <aside className="hidden w-60 shrink-0 border-r bg-sidebar text-sidebar-foreground md:block">
          <Sidebar roles={roles} />
        </aside>
        <main id="main-content" tabIndex={-1} className="flex-1 p-6 focus:outline-none">
          {children}
        </main>
      </div>
    </div>
  );
}
