"use client";

import type { RetentionPolicy } from "@lecture-assistant/api-client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useId, useState, type FormEvent } from "react";

import { useSubmit } from "@/components/auth/use-submit";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { useAuth } from "@/lib/auth/session";

const KEY = ["admin", "retention"];

/** How long audio and raw analytics are kept (admins, blueprint X2, ADR 0029). */
export function RetentionSettings() {
  const t = useTranslations("retention");
  const te = useTranslations("errors");
  const { client } = useAuth();
  const queryClient = useQueryClient();
  const headingId = useId();
  const { pending, error, run } = useSubmit();
  const [saved, setSaved] = useState(false);
  const policy = useQuery({
    queryKey: KEY,
    queryFn: async (): Promise<RetentionPolicy> => {
      const { data, error: failure } = await client.GET("/api/v1/admin/settings/retention");
      if (!data) throw Object.assign(new Error("retention failed"), { problem: failure });
      return data;
    },
  });

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setSaved(false);
    const ok = await run(async () => {
      const { data, error: failure } = await client.PUT("/api/v1/admin/settings/retention", {
        body: {
          audio_days: Number(form.get("audio_days")),
          events_months: Number(form.get("events_months")),
        },
      });
      if (!data) return failure ?? {};
      queryClient.setQueryData(KEY, data);
      return undefined;
    });
    setSaved(ok);
  }

  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-3">
      <h2 id={headingId} className="text-lg font-semibold">
        {t("title")}
      </h2>
      <p className="text-sm text-muted-foreground">{t("intro")}</p>
      {policy.isPending ? (
        <p role="status">{t("loading")}</p>
      ) : policy.isError ? (
        <Alert tone="error">{te("generic")}</Alert>
      ) : (
        <form
          key={`${policy.data.audio_days}-${policy.data.events_months}`}
          onSubmit={(event) => void onSubmit(event)}
          className="flex max-w-md flex-col gap-4"
        >
          {error && <Alert tone="error">{te(error)}</Alert>}
          {saved && <Alert tone="success">{t("saved")}</Alert>}
          <Field
            label={t("audioDays")}
            hint={t("audioDaysHint")}
            name="audio_days"
            type="number"
            min={0}
            max={3650}
            required
            defaultValue={policy.data.audio_days}
          />
          <Field
            label={t("eventsMonths")}
            hint={t("eventsMonthsHint")}
            name="events_months"
            type="number"
            min={1}
            max={120}
            required
            defaultValue={policy.data.events_months}
          />
          <Button type="submit" disabled={pending} className="self-start">
            {t("save")}
          </Button>
        </form>
      )}
    </section>
  );
}
