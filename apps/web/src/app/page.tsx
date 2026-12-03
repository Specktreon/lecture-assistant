import { Inbox } from "lucide-react";
import { useTranslations } from "next-intl";

import { AppShell } from "@/components/app-shell";
import { EmptyState } from "@/components/empty-state";

export default function HomePage() {
  const t = useTranslations("home");

  // Roles come from GET /me once auth lands (Milestone C); until then the sidebar is empty.
  return (
    <AppShell roles={[]}>
      <h1 className="mb-6 text-2xl font-semibold">{t("title")}</h1>
      <EmptyState icon={Inbox} title={t("emptyTitle")} body={t("emptyBody")} />
    </AppShell>
  );
}
