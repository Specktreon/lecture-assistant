import { useTranslations } from "next-intl";

import { Protected } from "@/components/auth/protected";
import { ProfileForm } from "@/components/dashboard/profile-form";
import { SettingsSections } from "@/components/settings/settings-sections";

export default function SettingsPage() {
  const t = useTranslations("profile");
  return (
    <Protected>
      <h1 className="mb-6 text-2xl font-semibold">{t("title")}</h1>
      <ProfileForm />
      <SettingsSections />
    </Protected>
  );
}
