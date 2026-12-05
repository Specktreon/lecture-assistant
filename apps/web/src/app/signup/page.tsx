import { useTranslations } from "next-intl";

import { AuthCard } from "@/components/auth/auth-card";
import { SignUpForm } from "@/components/auth/forms";

export default function Page() {
  const t = useTranslations("auth.signup");
  return (
    <AuthCard title={t("title")}>
      <SignUpForm />
    </AuthCard>
  );
}
