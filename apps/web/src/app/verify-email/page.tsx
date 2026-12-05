import Link from "next/link";
import { useTranslations } from "next-intl";

import { AuthCard } from "@/components/auth/auth-card";

export default function VerifyEmailPage() {
  const t = useTranslations("auth.verify");
  return (
    <AuthCard title={t("title")}>
      <div className="flex flex-col gap-4 text-sm">
        <p>{t("body")}</p>
        <p className="text-muted-foreground">{t("spam")}</p>
        <Link className="underline" href="/login">
          {t("toLogin")}
        </Link>
      </div>
    </AuthCard>
  );
}
