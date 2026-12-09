"use client";

import { RetentionSettings } from "@/components/settings/retention-settings";
import { DeleteAccount, DownloadMyData } from "@/components/settings/your-data";
import { useMe } from "@/lib/auth/session";

/** The settings page below the profile: my data for everyone, retention for admins. */
export function SettingsSections() {
  const { data: me } = useMe();
  if (!me) return null;
  return (
    <div className="mt-10 flex max-w-2xl flex-col gap-10">
      {me.roles.includes("admin") && <RetentionSettings />}
      <DownloadMyData />
      <DeleteAccount />
    </div>
  );
}
