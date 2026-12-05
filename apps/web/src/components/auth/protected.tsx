"use client";

import type { Role } from "@lecture-assistant/api-client";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useEffect } from "react";

import { AppShell } from "@/components/app-shell";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { hasRole, useAuth, useMe } from "@/lib/auth/session";
import { errorKey } from "@/lib/errors";

/**
 * Page wrapper for signed-in screens: sends visitors without a session to /login, loads
 * the profile and roles from the API, and hides pages that need a role the user lacks.
 * The API enforces the same rules; this only keeps the interface honest.
 */
export function Protected({ role, children }: { role?: Role; children: React.ReactNode }) {
  const t = useTranslations("auth.guard");
  const te = useTranslations("errors");
  const router = useRouter();
  const { session, signOut } = useAuth();
  const me = useMe();

  useEffect(() => {
    if (session === null) router.replace("/login");
  }, [session, router]);

  if (!session || me.isPending) {
    return (
      <p role="status" className="p-6 text-muted-foreground">
        {t("loading")}
      </p>
    );
  }

  if (me.isError) {
    const problem = (me.error as { problem?: unknown }).problem;
    return (
      <AppShell roles={[]}>
        <Alert tone="error">{te(errorKey(problem))}</Alert>
        <Button className="mt-4" variant="outline" onClick={() => void signOut()}>
          {t("signOut")}
        </Button>
      </AppShell>
    );
  }

  const roles = me.data.roles;
  const userMenu = (
    <div className="flex items-center gap-3">
      <span className="hidden text-sm sm:inline">{me.data.full_name || me.data.email}</span>
      <Button variant="outline" onClick={() => void signOut()}>
        {t("signOut")}
      </Button>
    </div>
  );

  return (
    <AppShell roles={roles} userMenu={userMenu}>
      {role && !hasRole(me.data, role) ? (
        <div>
          <h1 className="mb-2 text-2xl font-semibold">{t("notFoundTitle")}</h1>
          <p className="text-muted-foreground">{t("notFoundBody")}</p>
        </div>
      ) : (
        children
      )}
    </AppShell>
  );
}
