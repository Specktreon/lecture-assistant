import { getTranslations } from "next-intl/server";

import { AuthCard } from "@/components/auth/auth-card";
import { LoginForm } from "@/components/auth/forms";
import { Alert } from "@/components/ui/alert";

export default async function Page({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const t = await getTranslations("auth.login");
  const { deleted } = await searchParams;
  return (
    <AuthCard title={t("title")}>
      {deleted === "1" && (
        <div className="mb-4">
          <Alert tone="success">{t("deleted")}</Alert>
        </div>
      )}
      <LoginForm />
    </AuthCard>
  );
}
