import { useTranslations } from "next-intl";

import { AuthCard } from "@/components/auth/auth-card";
import { AcceptInviteForm } from "@/components/auth/forms";

export default function Page() {
  const t = useTranslations("auth.invite");
  return (
    <AuthCard title={t("title")}>
      <AcceptInviteForm />
    </AuthCard>
  );
}
