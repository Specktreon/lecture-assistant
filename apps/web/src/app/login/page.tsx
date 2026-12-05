import { useTranslations } from "next-intl";

import { AuthCard } from "@/components/auth/auth-card";
import { LoginForm } from "@/components/auth/forms";

export default function Page() {
  const t = useTranslations("auth.login");
  return (
    <AuthCard title={t("title")}>
      <LoginForm />
    </AuthCard>
  );
}
