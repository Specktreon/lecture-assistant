import { useTranslations } from "next-intl";

import { AuthCard } from "@/components/auth/auth-card";
import { EmailCallback } from "@/components/auth/forms";

export default function Page() {
  const t = useTranslations("auth.link");
  return (
    <AuthCard title={t("title")}>
      <EmailCallback />
    </AuthCard>
  );
}
