import Link from "next/link";
import { useTranslations } from "next-intl";

import { navForRoles, type Role } from "@/lib/navigation";

export function Sidebar({ roles }: { roles: readonly Role[] }) {
  const t = useTranslations("nav");
  const items = navForRoles(roles);

  return (
    <nav aria-label={t("label")} className="flex flex-col gap-1 p-3">
      {items.length > 0 && (
        <ul className="flex flex-col gap-1">
          {items.map(({ key, href, icon: Icon }) => (
            <li key={key}>
              <Link
                href={href}
                className="flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium hover:bg-muted"
              >
                <Icon aria-hidden="true" className="size-4" />
                {t(key)}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </nav>
  );
}
