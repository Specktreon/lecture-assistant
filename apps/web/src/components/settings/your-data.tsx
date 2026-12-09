"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";

import { useSubmit } from "@/components/auth/use-submit";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { useAuth } from "@/lib/auth/session";

/** Download everything the platform stores about me (GDPR access, `GET /me/export`). */
export function DownloadMyData() {
  const t = useTranslations("yourData");
  const te = useTranslations("errors");
  const { client } = useAuth();
  const [failed, setFailed] = useState(false);
  const headingId = useId();

  async function download() {
    setFailed(false);
    const { data, response } = await client.GET("/api/v1/me/export");
    if (!response.ok || !data) {
      setFailed(true);
      return;
    }
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = "my-data.json";
    link.click();
    URL.revokeObjectURL(url);
  }

  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-2">
      <h2 id={headingId} className="text-lg font-semibold">
        {t("downloadTitle")}
      </h2>
      <p className="text-sm text-muted-foreground">{t("downloadHelp")}</p>
      <Button variant="outline" className="self-start" onClick={() => void download()}>
        {t("download")}
      </Button>
      {failed && <Alert tone="error">{te("generic")}</Alert>}
    </section>
  );
}

/** Delete my account for good, after typing my password (GDPR erasure, `DELETE /me`). */
export function DeleteAccount() {
  const t = useTranslations("yourData");
  const te = useTranslations("errors");
  const { client, signOut } = useAuth();
  const queryClient = useQueryClient();
  const router = useRouter();
  const { pending, error, run } = useSubmit();
  const [open, setOpen] = useState(false);
  const headingId = useId();

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const password = String(new FormData(event.currentTarget).get("password") ?? "");
    const ok = await run(async () => {
      const { error: failure, response } = await client.DELETE("/api/v1/me", {
        body: { password },
      });
      return response.ok ? undefined : (failure ?? {});
    });
    if (!ok) return;
    await signOut();
    queryClient.clear();
    router.replace("/login?deleted=1");
  }

  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-2">
      <h2 id={headingId} className="text-lg font-semibold">
        {t("deleteTitle")}
      </h2>
      <p className="text-sm text-muted-foreground">{t("deleteHelp")}</p>
      {!open ? (
        <Button variant="outline" className="self-start" onClick={() => setOpen(true)}>
          {t("deleteStart")}
        </Button>
      ) : (
        <form
          onSubmit={(event) => void onSubmit(event)}
          className="flex max-w-md flex-col gap-3 rounded-md border border-destructive p-4"
        >
          <p className="text-sm font-medium">{t("deleteWarning")}</p>
          {error && <Alert tone="error">{te(error)}</Alert>}
          <Field
            label={t("password")}
            name="password"
            type="password"
            autoComplete="current-password"
            required
            autoFocus
          />
          <div className="flex gap-2">
            <Button type="submit" variant="destructive" disabled={pending}>
              {t("deleteConfirm")}
            </Button>
            <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
              {t("cancel")}
            </Button>
          </div>
        </form>
      )}
    </section>
  );
}
