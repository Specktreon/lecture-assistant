"use client";

import type { LectureOut } from "@lecture-assistant/api-client";
import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth/session";
import { lectureTiming, type LectureTiming } from "@/lib/courses";
import { cn } from "@/lib/utils";

const CHIP: Record<LectureTiming | "courseArchived", string> = {
  upcoming: "border-status-approved bg-status-approved-bg text-status-approved",
  past: "bg-muted text-muted-foreground",
  archived: "border-status-draft bg-status-draft-bg text-status-draft",
  courseArchived: "border-status-draft bg-status-draft-bg text-status-draft",
};

/** Status chip. Text always carries the meaning; colour only repeats it. */
export function Chip({ kind, children }: { kind: keyof typeof CHIP; children: React.ReactNode }) {
  return (
    <span className={cn("rounded-full border px-2 py-0.5 text-xs font-medium", CHIP[kind])}>
      {children}
    </span>
  );
}

export function LectureChip({ lecture }: { lecture: LectureOut }) {
  const t = useTranslations("lectures.timing");
  const timing = lectureTiming(lecture);
  return <Chip kind={timing}>{t(timing)}</Chip>;
}

/** Shown for 404s: the user may not know whether the course exists (blueprint section 9). */
export function NotFoundPanel({ showJoin = true }: { showJoin?: boolean }) {
  const t = useTranslations("courses.notFound");
  return (
    <div className="flex max-w-prose flex-col gap-3">
      <h1 className="text-2xl font-semibold">{t("title")}</h1>
      <p className="text-muted-foreground">{t("body")}</p>
      {showJoin && (
        <p>
          <Link href="/courses#join" className="font-medium underline underline-offset-4">
            {t("join")}
          </Link>
        </p>
      )}
    </div>
  );
}

/** Copy text with a polite confirmation for screen readers. */
export function CopyButton({ text, label }: { text: string; label: string }) {
  const t = useTranslations("courses");
  const [copied, setCopied] = useState(false);
  return (
    <span className="inline-flex items-center gap-2">
      <Button
        type="button"
        variant="outline"
        className="h-8"
        onClick={() => {
          void navigator.clipboard?.writeText(text).then(() => setCopied(true));
        }}
      >
        {label}
      </Button>
      <span role="status" className="text-sm text-muted-foreground">
        {copied ? t("copied") : ""}
      </span>
    </span>
  );
}

export function useLanguages() {
  const { client } = useAuth();
  return useQuery({
    queryKey: ["languages"],
    queryFn: async () => (await client.GET("/api/v1/languages")).data?.items ?? [],
  });
}

export function absoluteUrl(path: string): string {
  return typeof window === "undefined" ? path : `${window.location.origin}${path}`;
}
