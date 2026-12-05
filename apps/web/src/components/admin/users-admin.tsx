"use client";

import type { AdminUser, Role } from "@lecture-assistant/api-client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { useId, useState, type FormEvent } from "react";

import { useSubmit } from "@/components/auth/use-submit";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input, Select } from "@/components/ui/input";
import { useAuth, useMe } from "@/lib/auth/session";

const ROLES: readonly Role[] = ["student", "teacher", "admin"];
type Status = "active" | "disabled";

interface Filters {
  q: string;
  role: Role | "";
  status: Status | "";
}

function useUsers(filters: Filters) {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["admin", "users", filters],
    queryFn: async () => {
      const { data, error } = await client.GET("/api/v1/admin/users", {
        params: {
          query: {
            q: filters.q || undefined,
            role: filters.role || undefined,
            status: filters.status || undefined,
            limit: 100,
          },
        },
      });
      if (!data) throw Object.assign(new Error("users failed"), { problem: error });
      return data;
    },
  });
}

function useInvitations() {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["admin", "invitations"],
    queryFn: async () => (await client.GET("/api/v1/admin/invitations")).data?.items ?? [],
  });
}

export function UsersAdmin() {
  const t = useTranslations("admin.users");
  const [filters, setFilters] = useState<Filters>({ q: "", role: "", status: "" });

  return (
    <div className="flex flex-col gap-10">
      <h1 className="text-2xl font-semibold">{t("title")}</h1>
      <InviteSection />
      <section aria-labelledby="users-heading" className="flex flex-col gap-4">
        <h2 id="users-heading" className="text-lg font-semibold">
          {t("listTitle")}
        </h2>
        <FilterBar filters={filters} onChange={setFilters} />
        <UserTable filters={filters} />
      </section>
    </div>
  );
}

function FilterBar({ filters, onChange }: { filters: Filters; onChange(f: Filters): void }) {
  const t = useTranslations("admin.users");
  const tr = useTranslations("roles");
  const id = useId();

  return (
    <form
      role="search"
      className="flex flex-wrap items-end gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        onChange({
          q: String(form.get("q") ?? "").trim(),
          role: String(form.get("role") ?? "") as Filters["role"],
          status: String(form.get("status") ?? "") as Filters["status"],
        });
      }}
    >
      <div className="flex flex-col gap-1.5">
        <label htmlFor={`${id}-q`} className="text-sm font-medium">
          {t("search")}
        </label>
        <Input id={`${id}-q`} name="q" type="search" defaultValue={filters.q} maxLength={100} />
      </div>
      <div className="flex flex-col gap-1.5">
        <label htmlFor={`${id}-role`} className="text-sm font-medium">
          {t("role")}
        </label>
        <Select id={`${id}-role`} name="role" defaultValue={filters.role}>
          <option value="">{t("any")}</option>
          {ROLES.map((role) => (
            <option key={role} value={role}>
              {tr(role)}
            </option>
          ))}
        </Select>
      </div>
      <div className="flex flex-col gap-1.5">
        <label htmlFor={`${id}-status`} className="text-sm font-medium">
          {t("status")}
        </label>
        <Select id={`${id}-status`} name="status" defaultValue={filters.status}>
          <option value="">{t("any")}</option>
          <option value="active">{t("active")}</option>
          <option value="disabled">{t("disabled")}</option>
        </Select>
      </div>
      <Button type="submit" variant="outline">
        {t("apply")}
      </Button>
    </form>
  );
}

function UserTable({ filters }: { filters: Filters }) {
  const t = useTranslations("admin.users");
  const te = useTranslations("errors");
  const users = useUsers(filters);
  const { data: me } = useMe();
  const { error, run } = useSubmit();

  if (users.isPending) return <p role="status">{t("loading")}</p>;
  if (users.isError) return <Alert tone="error">{te("generic")}</Alert>;
  if (users.data.items.length === 0) return <p>{t("none")}</p>;

  return (
    <div className="flex flex-col gap-3">
      {error && <Alert tone="error">{te(error)}</Alert>}
      <p className="text-sm text-muted-foreground">{t("total", { count: users.data.total })}</p>
      <div className="overflow-x-auto rounded-lg border">
        <table className="w-full text-left text-sm">
          <caption className="sr-only">{t("listTitle")}</caption>
          <thead className="bg-muted">
            <tr>
              <th scope="col" className="px-3 py-2 font-medium">
                {t("user")}
              </th>
              <th scope="col" className="px-3 py-2 font-medium">
                {t("roles")}
              </th>
              <th scope="col" className="px-3 py-2 font-medium">
                {t("status")}
              </th>
            </tr>
          </thead>
          <tbody>
            {users.data.items.map((user) => (
              <UserRow key={user.id} user={user} isSelf={user.id === me?.id} run={run} />
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function UserRow({
  user,
  isSelf,
  run,
}: {
  user: AdminUser;
  isSelf: boolean;
  run(action: () => Promise<unknown>): Promise<boolean>;
}) {
  const t = useTranslations("admin.users");
  const tr = useTranslations("roles");
  const { client } = useAuth();
  const queryClient = useQueryClient();
  const label = user.full_name || user.email;
  const missing = ROLES.filter((role) => !user.roles.includes(role));
  const selectId = useId();

  async function mutate(action: () => Promise<{ error?: unknown; response: Response }>) {
    const ok = await run(async () => {
      const { error, response } = await action();
      return response.ok ? undefined : (error ?? {});
    });
    if (ok) {
      await queryClient.invalidateQueries({ queryKey: ["admin"] });
      if (isSelf) await queryClient.invalidateQueries({ queryKey: ["me"] });
    }
  }

  const path = { user_id: user.id };

  return (
    <tr className="border-t align-top">
      <td className="px-3 py-2">
        <div className="font-medium">{user.full_name || "—"}</div>
        <div className="text-muted-foreground">{user.email}</div>
      </td>
      <td className="px-3 py-2">
        <ul className="flex flex-wrap gap-2">
          {user.roles.map((role) => (
            <li key={role} className="flex items-center gap-1 rounded-full border px-2 py-0.5">
              <span>{tr(role)}</span>
              <button
                type="button"
                className="rounded-full px-1 hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
                aria-label={t("revoke", { role: tr(role), user: label })}
                onClick={() =>
                  void mutate(() =>
                    client.DELETE("/api/v1/admin/users/{user_id}/roles/{role}", {
                      params: { path: { ...path, role } },
                    }),
                  )
                }
              >
                ×
              </button>
            </li>
          ))}
        </ul>
        {missing.length > 0 && (
          <form
            className="mt-2 flex items-center gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              const role = new FormData(event.currentTarget).get("role") as Role;
              void mutate(() =>
                client.PUT("/api/v1/admin/users/{user_id}/roles/{role}", {
                  params: { path: { ...path, role } },
                }),
              );
            }}
          >
            <label htmlFor={selectId} className="sr-only">
              {t("roleToGrant", { user: label })}
            </label>
            <Select id={selectId} name="role" className="h-8 w-auto">
              {missing.map((role) => (
                <option key={role} value={role}>
                  {tr(role)}
                </option>
              ))}
            </Select>
            <Button type="submit" variant="outline" className="h-8">
              {t("grant")}
            </Button>
          </form>
        )}
      </td>
      <td className="px-3 py-2">
        <div className="mb-2">{user.status === "active" ? t("active") : t("disabled")}</div>
        {!isSelf && (
          <Button
            variant="outline"
            className="h-8"
            aria-label={
              user.status === "active"
                ? t("disableUser", { user: label })
                : t("enableUser", { user: label })
            }
            onClick={() =>
              void mutate(() =>
                client.PATCH("/api/v1/admin/users/{user_id}", {
                  params: { path },
                  body: { status: user.status === "active" ? "disabled" : "active" },
                }),
              )
            }
          >
            {user.status === "active" ? t("disable") : t("enable")}
          </Button>
        )}
      </td>
    </tr>
  );
}

function InviteSection() {
  const t = useTranslations("admin.invite");
  const te = useTranslations("errors");
  const tr = useTranslations("roles");
  const format = useFormatter();
  const { client } = useAuth();
  const queryClient = useQueryClient();
  const invitations = useInvitations();
  const { pending, error, run } = useSubmit();
  const [sentTo, setSentTo] = useState<string | null>(null);
  const roleId = useId();

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    const email = String(form.get("email") ?? "");
    setSentTo(null);
    const ok = await run(async () => {
      const { error: failure, response } = await client.POST("/api/v1/admin/invitations", {
        body: { email, role: form.get("role") === "admin" ? "admin" : "teacher" },
      });
      return response.ok ? undefined : (failure ?? {});
    });
    if (ok) {
      setSentTo(email);
      formElement.reset();
      await queryClient.invalidateQueries({ queryKey: ["admin", "invitations"] });
    }
  }

  return (
    <section aria-labelledby="invite-heading" className="flex flex-col gap-4">
      <h2 id="invite-heading" className="text-lg font-semibold">
        {t("title")}
      </h2>
      <form onSubmit={onSubmit} className="flex flex-wrap items-end gap-3" noValidate>
        <div className="min-w-64">
          <Field label={t("email")} name="email" type="email" autoComplete="off" required />
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={roleId} className="text-sm font-medium">
            {t("role")}
          </label>
          <Select id={roleId} name="role" defaultValue="teacher">
            <option value="teacher">{tr("teacher")}</option>
            <option value="admin">{tr("admin")}</option>
          </Select>
        </div>
        <Button type="submit" disabled={pending}>
          {t("submit")}
        </Button>
      </form>
      {error && <Alert tone="error">{te(error)}</Alert>}
      {sentTo && <Alert tone="success">{t("sent", { email: sentTo })}</Alert>}
      {invitations.data && invitations.data.length > 0 && (
        <ul className="flex flex-col gap-1 text-sm" aria-label={t("listLabel")}>
          {invitations.data.map((inv) => (
            <li key={inv.id}>
              {inv.email} · {tr(inv.role)} · {t(`status.${inv.status}`)} ·{" "}
              {format.dateTime(new Date(inv.expires_at), { dateStyle: "medium" })}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
