"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import type { FormEvent } from "react";

import { useSubmit } from "@/components/auth/use-submit";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { useAuth } from "@/lib/auth/session";

/** Join a course with the code the teacher shares (blueprint C2). */
export function JoinCourseForm({ defaultCode = "" }: { defaultCode?: string }) {
  const t = useTranslations("courses.join");
  const te = useTranslations("errors");
  const { client } = useAuth();
  const router = useRouter();
  const queryClient = useQueryClient();
  const { pending, error, run } = useSubmit();

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const code = String(new FormData(event.currentTarget).get("code") ?? "").trim();
    let courseId: string | undefined;
    await run(async () => {
      const { data, error: failure } = await client.POST("/api/v1/courses/join", {
        body: { code },
      });
      courseId = data?.id;
      return data ? undefined : (failure ?? {});
    });
    if (courseId) {
      await queryClient.invalidateQueries({ queryKey: ["courses"] });
      router.push(`/courses/${courseId}`);
    }
  }

  return (
    <section id="join" aria-labelledby="join-heading" className="flex flex-col gap-3">
      <h2 id="join-heading" className="text-lg font-semibold">
        {t("title")}
      </h2>
      <form onSubmit={onSubmit} className="flex flex-wrap items-end gap-3" noValidate>
        <div className="w-56">
          <Field
            label={t("code")}
            hint={t("hint")}
            name="code"
            defaultValue={defaultCode}
            autoComplete="off"
            autoCapitalize="characters"
            spellCheck={false}
            maxLength={20}
            required
          />
        </div>
        <Button type="submit" disabled={pending} className="mb-7">
          {t("submit")}
        </Button>
      </form>
      {error && <Alert tone="error">{te(error)}</Alert>}
    </section>
  );
}
