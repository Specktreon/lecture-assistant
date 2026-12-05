"use client";

import { BookOpen, GraduationCap } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";

import { EmptyState } from "@/components/empty-state";
import { Alert } from "@/components/ui/alert";
import { hasRole, useMe } from "@/lib/auth/session";

/** Role-aware home. Courses arrive in Phase 2, so each role sees its empty state. */
export function Dashboard() {
  const t = useTranslations("dashboard");
  const { data: me } = useMe();
  if (!me) return null;
  const name = me.full_name || me.email;

  return (
    <div className="flex flex-col gap-8">
      <h1 className="text-2xl font-semibold">{t("welcome", { name })}</h1>
      {me.roles.length === 0 && <Alert>{t("noRole")}</Alert>}
      {hasRole(me, "student") && (
        <section aria-labelledby="student-heading" className="flex flex-col gap-3">
          <h2 id="student-heading" className="text-lg font-semibold">
            {t("student.title")}
          </h2>
          <EmptyState
            icon={BookOpen}
            title={t("student.emptyTitle")}
            body={t("student.emptyBody")}
          />
        </section>
      )}
      {hasRole(me, "teacher") && (
        <section aria-labelledby="teacher-heading" className="flex flex-col gap-3">
          <h2 id="teacher-heading" className="text-lg font-semibold">
            {t("teacher.title")}
          </h2>
          <EmptyState
            icon={GraduationCap}
            title={t("teacher.emptyTitle")}
            body={t("teacher.emptyBody")}
          />
        </section>
      )}
      {hasRole(me, "admin") && (
        <section aria-labelledby="admin-heading" className="flex flex-col gap-3">
          <h2 id="admin-heading" className="text-lg font-semibold">
            {t("admin.title")}
          </h2>
          <ul className="grid gap-3 sm:grid-cols-2">
            <li>
              <Link
                href="/admin/users"
                className="block rounded-lg border p-4 hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
              >
                <span className="font-medium">{t("admin.users")}</span>
                <span className="mt-1 block text-sm text-muted-foreground">
                  {t("admin.usersBody")}
                </span>
              </Link>
            </li>
            <li>
              <Link
                href="/admin/audit-log"
                className="block rounded-lg border p-4 hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
              >
                <span className="font-medium">{t("admin.audit")}</span>
                <span className="mt-1 block text-sm text-muted-foreground">
                  {t("admin.auditBody")}
                </span>
              </Link>
            </li>
          </ul>
        </section>
      )}
    </div>
  );
}
