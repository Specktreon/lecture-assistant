"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { useId, useState } from "react";

import { useSubmit } from "@/components/auth/use-submit";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth/session";
import { ApiError, isNotFound, unwrap } from "@/lib/courses";

const MAX_SLIDES_BYTES = 50 * 1024 * 1024;

export function useSlides(lectureId: string) {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["lectures", lectureId, "slides"],
    queryFn: () =>
      unwrap(
        client.GET("/api/v1/lectures/{lecture_id}/slides", {
          params: { path: { lecture_id: lectureId } },
        }),
      ),
    retry: (count, error) => !isNotFound(error) && count < 2,
  });
}

/** The lecture's slides (one PDF). Staff upload, replace and delete them; the AI uses
 * their text as context. Students download them once the materials are published. */
export function SlidesSection({ lectureId, manage }: { lectureId: string; manage: boolean }) {
  const t = useTranslations("slides");
  const te = useTranslations("errors");
  const format = useFormatter();
  const { client } = useAuth();
  const queryClient = useQueryClient();
  const slides = useSlides(lectureId);
  const inputId = useId();
  const [file, setFile] = useState<File | null>(null);
  const [tooLarge, setTooLarge] = useState(false);
  const { pending, error, run } = useSubmit();
  const path = { lecture_id: lectureId };
  const current = slides.data;

  if (!manage && !current) return null;

  async function refresh() {
    await queryClient.invalidateQueries({ queryKey: ["lectures", lectureId, "slides"] });
  }

  async function upload() {
    if (!file) return;
    setTooLarge(file.size > MAX_SLIDES_BYTES);
    if (file.size > MAX_SLIDES_BYTES) return;
    const ok = await run(async () => {
      const { error: failure, response } = await client.PUT(
        "/api/v1/lectures/{lecture_id}/slides",
        {
          params: { path },
          body: file as unknown as string,
          bodySerializer: (body: unknown) => body as BodyInit,
          headers: { "content-type": "application/pdf" },
        },
      );
      return response.ok ? undefined : (failure ?? {});
    });
    if (ok) {
      setFile(null);
      await refresh();
    }
  }

  async function remove() {
    const ok = await run(async () => {
      const { error: failure, response } = await client.DELETE(
        "/api/v1/lectures/{lecture_id}/slides",
        { params: { path } },
      );
      return response.ok ? undefined : (failure ?? {});
    });
    if (ok) queryClient.setQueryData(["lectures", lectureId, "slides"], undefined);
    await refresh();
  }

  async function download() {
    await run(async () => {
      const {
        data,
        response,
        error: failure,
      } = await client.GET("/api/v1/lectures/{lecture_id}/slides/file", {
        params: { path },
        parseAs: "blob",
      });
      if (!response.ok || !(data instanceof Blob)) throw new ApiError(response.status, failure);
      const url = URL.createObjectURL(data);
      const link = document.createElement("a");
      link.href = url;
      link.download = "slides.pdf";
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
      return undefined;
    });
  }

  return (
    <section aria-labelledby="slides-heading" className="flex flex-col gap-3">
      <h2 id="slides-heading" className="text-lg font-semibold">
        {t("title")}
      </h2>
      {manage && <p className="max-w-prose text-sm text-muted-foreground">{t("explain")}</p>}
      {current ? (
        <p>
          {t("summary", {
            pages: current.page_count,
            withText: current.pages_with_text,
            date: format.dateTime(new Date(current.uploaded_at), { dateStyle: "medium" }),
          })}
        </p>
      ) : slides.isSuccess || isNotFound(slides.error) ? (
        <p>{t("none")}</p>
      ) : null}
      {current && manage && current.pages_with_text === 0 && <Alert>{t("noText")}</Alert>}
      <div className="flex flex-wrap items-end gap-3">
        {current && (
          <Button variant="outline" disabled={pending} onClick={() => void download()}>
            {t("download")}
          </Button>
        )}
        {manage && current && (
          <Button variant="outline" disabled={pending} onClick={() => void remove()}>
            {t("delete")}
          </Button>
        )}
      </div>
      {manage && (
        <form
          className="flex flex-wrap items-end gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            void upload();
          }}
        >
          <div className="flex w-full max-w-full min-w-0 flex-col gap-1.5 sm:w-auto">
            <label htmlFor={inputId} className="text-sm font-medium">
              {current ? t("replace") : t("file")}
            </label>
            <input
              id={inputId}
              type="file"
              accept="application/pdf,.pdf"
              disabled={pending}
              onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              className="w-full max-w-full min-w-0 text-sm file:mr-3 file:rounded-md file:border file:bg-background file:px-3 file:py-1.5"
            />
          </div>
          <Button type="submit" disabled={!file || pending}>
            {t("upload")}
          </Button>
        </form>
      )}
      {tooLarge && <Alert tone="error">{t("tooLarge")}</Alert>}
      {error && <Alert tone="error">{te(error)}</Alert>}
    </section>
  );
}
