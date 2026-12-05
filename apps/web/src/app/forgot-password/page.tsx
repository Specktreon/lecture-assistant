import { useTranslations } from "next-intl";

import { AuthCard } from "@/components/auth/auth-card";
import { ForgotPasswordForm } from "@/components/auth/forms";

export default function Page() {
  const t = useTranslations("auth.forgot");
  return (
    <AuthCard title={t("title")}>
      <ForgotPasswordForm />
    </AuthCard>
  );
}
