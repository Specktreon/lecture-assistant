"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useId, useState, type FormEvent } from "react";

import { useSubmit } from "@/components/auth/use-submit";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Select } from "@/components/ui/input";
import { useAuth, useMe } from "@/lib/auth/session";

export function ProfileForm() {
  const t = useTranslations("profile");
  const te = useTranslations("errors");
  const { client } = useAuth();
  const queryClient = useQueryClient();
  const { data: me } = useMe();
  const languageId = useId();
  const { pending, error, run } = useSubmit();
  const [saved, setSaved] = useState(false);
  const languages = useQuery({
    queryKey: ["languages"],
    queryFn: async () => (await client.GET("/api/v1/languages")).data?.items ?? [],
  });

  if (!me) return null;

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setSaved(false);
    const ok = await run(async () => {
      const { data, error: failure } = await client.PATCH("/api/v1/me", {
        body: {
          full_name: String(form.get("full_name") ?? ""),
          preferred_language: String(form.get("preferred_language") ?? ""),
        },
      });
      if (!data) return failure ?? {};
      queryClient.setQueryData(["me"], data);
      return undefined;
    });
    setSaved(ok);
  }

  return (
    <form onSubmit={onSubmit} className="flex max-w-md flex-col gap-4">
      {error && <Alert tone="error">{te(error)}</Alert>}
      {saved && <Alert tone="success">{t("saved")}</Alert>}
      <Field label={t("email")} value={me.email} readOnly disabled />
      <Field
        label={t("fullName")}
        name="full_name"
        defaultValue={me.full_name}
        required
        maxLength={120}
      />
      <div className="flex flex-col gap-1.5">
        <label htmlFor={languageId} className="text-sm font-medium">
          {t("language")}
        </label>
        <Select
          id={languageId}
          name="preferred_language"
          defaultValue={me.preferred_language}
          aria-describedby={`${languageId}-hint`}
        >
          {(
            languages.data ?? [
              { code: me.preferred_language, native_name: me.preferred_language, name: "" },
            ]
          ).map((lang) => (
            <option key={lang.code} value={lang.code}>
              {lang.native_name}
            </option>
          ))}
        </Select>
        <p id={`${languageId}-hint`} className="text-sm text-muted-foreground">
          {t("languageHint")}
        </p>
      </div>
      <Button type="submit" disabled={pending} className="self-start">
        {t("save")}
      </Button>
    </form>
  );
}
