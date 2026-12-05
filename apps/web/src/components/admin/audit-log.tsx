"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth/session";

/** Newest-first audit trail, paged with `before_id`. */
export function AuditLog() {
  const t = useTranslations("admin.audit");
  const te = useTranslations("errors");
  const format = useFormatter();
  const { client } = useAuth();
  const pages = useInfiniteQuery({
    queryKey: ["admin", "audit"],
    initialPageParam: undefined as number | undefined,
    queryFn: async ({ pageParam }) => {
      const { data, error } = await client.GET("/api/v1/admin/audit-log", {
        params: { query: { before_id: pageParam, limit: 50 } },
      });
      if (!data) throw Object.assign(new Error("audit failed"), { problem: error });
      return data;
    },
    getNextPageParam: (last) => last.next_before_id ?? undefined,
  });

  const entries = pages.data?.pages.flatMap((page) => page.items) ?? [];

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-2xl font-semibold">{t("title")}</h1>
      {pages.isPending && <p role="status">{t("loading")}</p>}
      {pages.isError && <Alert tone="error">{te("generic")}</Alert>}
      {pages.isSuccess && entries.length === 0 && <p>{t("none")}</p>}
      {entries.length > 0 && (
        <div className="overflow-x-auto rounded-lg border">
          <table className="w-full text-left text-sm">
            <caption className="sr-only">{t("title")}</caption>
            <thead className="bg-muted">
              <tr>
                <th scope="col" className="px-3 py-2 font-medium">
                  {t("when")}
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  {t("actor")}
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  {t("action")}
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  {t("target")}
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  {t("change")}
                </th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => (
                <tr key={entry.id} className="border-t align-top">
                  <td className="px-3 py-2 whitespace-nowrap">
                    {format.dateTime(new Date(entry.created_at), {
                      dateStyle: "medium",
                      timeStyle: "short",
                    })}
                  </td>
                  <td className="px-3 py-2">{entry.actor_email ?? t("system")}</td>
                  <td className="px-3 py-2 font-mono">{entry.action}</td>
                  <td className="px-3 py-2">
                    {entry.target_type} <span className="font-mono text-xs">{entry.target_id}</span>
                  </td>
                  <td className="px-3 py-2 font-mono text-xs">
                    {entry.before != null && <div>− {JSON.stringify(entry.before)}</div>}
                    {entry.after != null && <div>+ {JSON.stringify(entry.after)}</div>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {pages.hasNextPage && (
        <Button
          variant="outline"
          className="self-start"
          disabled={pages.isFetchingNextPage}
          onClick={() => void pages.fetchNextPage()}
        >
          {t("more")}
        </Button>
      )}
    </div>
  );
}
