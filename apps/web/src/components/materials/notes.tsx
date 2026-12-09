"use client";

import type {
  Block,
  Checked,
  MaterialsView,
  NotesEdit,
  SummaryEdit,
} from "@lecture-assistant/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { useId, useState } from "react";

import { useSubmit } from "@/components/auth/use-submit";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input, Select, Textarea } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/session";
import { lineHref, materialsKey } from "@/lib/materials";
import { clock } from "@/lib/transcripts";

type BlockKind = Block["kind"];
const KINDS: BlockKind[] = [
  "key_point",
  "definition",
  "explanation",
  "example",
  "formula",
  "relationship",
];

/** Needs the teacher's attention before publishing (mirrors the API). */
export function isFlagged(item: Pick<Checked, "resolved" | "uncertain" | "verdict">): boolean {
  return (
    !item.resolved &&
    (Boolean(item.uncertain) || item.verdict === "partial" || item.verdict === "unsupported")
  );
}

export function Sources({
  lectureId,
  sources,
  times,
}: {
  lectureId: string;
  sources: number[];
  times: Map<number, number>;
}) {
  const t = useTranslations("materials");
  if (!sources.length) return null;
  return (
    <span className="ms-2 inline-flex flex-wrap gap-1 align-middle">
      {sources.map((seq) => {
        const at = times.get(seq);
        const label = at === undefined ? `#${seq + 1}` : clock(at);
        return (
          <Link
            key={seq}
            href={lineHref(lectureId, seq)}
            aria-label={t("source", { label })}
            className="rounded border px-1.5 font-mono text-xs text-muted-foreground underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-ring"
          >
            {label}
          </Link>
        );
      })}
    </span>
  );
}

export function Flag({
  item,
}: {
  item: Pick<Checked, "verdict" | "reason"> & { uncertain?: boolean };
}) {
  const t = useTranslations("materials");
  return (
    <p className="mt-1 rounded-md border-l-4 border-status-draft bg-status-draft-bg px-2 py-1 text-sm text-status-draft">
      {item.verdict && item.verdict !== "supported"
        ? t(`verdict.${item.verdict}`)
        : t("verdict.uncertain")}
      {item.reason ? ` ${item.reason}` : ""}
    </p>
  );
}

function BlockText({ block }: { block: Pick<Block, "kind" | "text"> }) {
  return block.kind === "formula" ? (
    <code className="font-mono break-words">{block.text}</code>
  ) : (
    <>{block.text}</>
  );
}

export function NotesPanel({
  lectureId,
  view,
  times,
}: {
  lectureId: string;
  view: MaterialsView;
  times: Map<number, number>;
}) {
  const t = useTranslations("materials");
  const [editing, setEditing] = useState(false);
  const notes = view.notes;
  if (!notes || notes.content.sections.length === 0) {
    return <p className="text-muted-foreground">{t("noNotes")}</p>;
  }
  if (editing) {
    return <NotesEditor lectureId={lectureId} view={view} onDone={() => setEditing(false)} />;
  }
  return (
    <div className="flex flex-col gap-6">
      {view.can_edit && (
        <Button variant="outline" className="self-start" onClick={() => setEditing(true)}>
          {t("editNotes")}
        </Button>
      )}
      {notes.content.sections.map((section) => (
        <section key={section.id} aria-labelledby={`section-${section.id}`}>
          <h2 id={`section-${section.id}`} className="mb-2 text-lg font-semibold">
            {section.title}
          </h2>
          <ul className="flex flex-col gap-3">
            {(section.blocks ?? []).map((block) => (
              <li key={block.id} data-block={block.id}>
                <span className="me-2 text-xs font-medium tracking-wide text-muted-foreground uppercase">
                  {t(`kind.${block.kind ?? "key_point"}`)}
                </span>
                <BlockText block={{ kind: block.kind ?? "key_point", text: block.text }} />
                <Sources lectureId={lectureId} sources={block.sources ?? []} times={times} />
                {view.can_edit && isFlagged(block) && <Flag item={block} />}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

interface DraftBlock {
  id?: string;
  kind: BlockKind;
  text: string;
  resolved: boolean;
  original: Block | null;
}
interface DraftSection {
  key: string;
  id?: string;
  title: string;
  blocks: DraftBlock[];
}

let counter = 0;
const nextKey = () => `new-${(counter += 1)}`;

function NotesEditor({
  lectureId,
  view,
  onDone,
}: {
  lectureId: string;
  view: MaterialsView;
  onDone: () => void;
}) {
  const t = useTranslations("materials");
  const te = useTranslations("errors");
  const { client } = useAuth();
  const queryClient = useQueryClient();
  const { pending, error, run } = useSubmit();
  const notes = view.notes!;
  const [sections, setSections] = useState<DraftSection[]>(() =>
    notes.content.sections.map((section) => ({
      key: section.id,
      id: section.id,
      title: section.title,
      blocks: (section.blocks ?? []).map((block) => ({
        id: block.id,
        kind: block.kind ?? "key_point",
        text: block.text,
        resolved: Boolean(block.resolved),
        original: block,
      })),
    })),
  );

  const change = (index: number, update: (section: DraftSection) => DraftSection) =>
    setSections((all) => all.map((section, i) => (i === index ? update(section) : section)));
  const changeBlock = (s: number, b: number, patch: Partial<DraftBlock>) =>
    change(s, (section) => ({
      ...section,
      blocks: section.blocks.map((block, i) => (i === b ? { ...block, ...patch } : block)),
    }));

  async function save() {
    const body: NotesEdit = {
      base_version: notes.version,
      sections: sections.map((section) => ({
        id: section.id,
        title: section.title,
        blocks: section.blocks
          .filter((block) => block.text.trim())
          .map((block) => ({
            id: block.id,
            kind: block.kind,
            text: block.text,
            resolved: block.resolved,
          })),
      })),
    };
    const ok = await run(async () => {
      const { error: failure, response } = await client.PUT(
        "/api/v1/lectures/{lecture_id}/materials/notes",
        { params: { path: { lecture_id: lectureId } }, body },
      );
      return response.ok ? undefined : (failure ?? {});
    });
    await queryClient.invalidateQueries({ queryKey: materialsKey(lectureId) });
    if (ok) onDone();
  }

  return (
    <form
      className="flex flex-col gap-6"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      {sections.map((section, s) => (
        <fieldset key={section.key} className="flex flex-col gap-3 rounded-lg border p-3">
          <legend className="sr-only">{section.title}</legend>
          <TitleField
            value={section.title}
            onChange={(title) => change(s, (current) => ({ ...current, title }))}
          />
          {section.blocks.map((block, b) => (
            <BlockField
              key={block.id ?? `${section.key}-${b}`}
              block={block}
              onChange={(patch) => changeBlock(s, b, patch)}
              onRemove={() =>
                change(s, (current) => ({
                  ...current,
                  blocks: current.blocks.filter((_, i) => i !== b),
                }))
              }
            />
          ))}
          <Button
            type="button"
            variant="outline"
            className="self-start"
            onClick={() =>
              change(s, (current) => ({
                ...current,
                blocks: [
                  ...current.blocks,
                  { kind: "key_point", text: "", resolved: false, original: null },
                ],
              }))
            }
          >
            {t("addBlock")}
          </Button>
        </fieldset>
      ))}
      <Button
        type="button"
        variant="outline"
        className="self-start"
        onClick={() =>
          setSections((all) => [...all, { key: nextKey(), title: t("newSection"), blocks: [] }])
        }
      >
        {t("addSection")}
      </Button>
      <div className="flex gap-2">
        <Button type="submit" disabled={pending}>
          {t("save")}
        </Button>
        <Button type="button" variant="outline" onClick={onDone}>
          {t("cancel")}
        </Button>
      </div>
      {error && <Alert tone="error">{te(error)}</Alert>}
    </form>
  );
}

function TitleField({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const t = useTranslations("materials");
  const id = useId();
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="text-sm font-medium">
        {t("sectionTitle")}
      </label>
      <Input
        id={id}
        value={value}
        maxLength={200}
        required
        onChange={(event) => onChange(event.target.value)}
      />
    </div>
  );
}

function BlockField({
  block,
  onChange,
  onRemove,
}: {
  block: DraftBlock;
  onChange: (patch: Partial<DraftBlock>) => void;
  onRemove: () => void;
}) {
  const t = useTranslations("materials");
  const kindId = useId();
  const textId = useId();
  // A doubted block stays flagged until the teacher rewrites it or keeps it as is.
  const doubted =
    block.original !== null && isFlagged(block.original) && block.text === block.original.text;
  return (
    <div
      className={`flex flex-col gap-2 rounded-md p-2 ${doubted && !block.resolved ? "border-l-4 border-status-draft" : ""}`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor={kindId} className="text-sm">
          {t("blockKind")}
        </label>
        <Select
          id={kindId}
          value={block.kind}
          onChange={(event) => onChange({ kind: event.target.value as BlockKind })}
        >
          {KINDS.map((kind) => (
            <option key={kind} value={kind}>
              {t(`kind.${kind}`)}
            </option>
          ))}
        </Select>
        <Button type="button" variant="ghost" onClick={onRemove}>
          {t("removeBlock")}
        </Button>
      </div>
      <label htmlFor={textId} className="sr-only">
        {t("blockText")}
      </label>
      <Textarea
        id={textId}
        value={block.text}
        maxLength={4000}
        rows={Math.min(8, Math.max(2, Math.ceil(block.text.length / 80)))}
        onChange={(event) => onChange({ text: event.target.value })}
      />
      {block.original && doubted && (
        <>
          <Flag item={block.original} />
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={block.resolved}
              onChange={(event) => onChange({ resolved: event.target.checked })}
              className="size-4 accent-primary"
            />
            {t("keep")}
          </label>
        </>
      )}
    </div>
  );
}

export function SummaryPanel({
  lectureId,
  view,
  times,
}: {
  lectureId: string;
  view: MaterialsView;
  times: Map<number, number>;
}) {
  const t = useTranslations("materials");
  const te = useTranslations("errors");
  const { client } = useAuth();
  const queryClient = useQueryClient();
  const { pending, error, run } = useSubmit();
  const [draft, setDraft] = useState<
    { id?: string; text: string; resolved: boolean; original: Checked | null }[] | null
  >(null);
  const summary = view.summary;
  if (!summary || summary.content.points.length === 0) {
    return <p className="text-muted-foreground">{t("noSummary")}</p>;
  }

  async function save() {
    if (!draft || !summary) return;
    const body: SummaryEdit = {
      base_version: summary.version,
      points: draft
        .filter((point) => point.text.trim())
        .map(({ id, text, resolved }) => ({ id, text, resolved })),
    };
    const ok = await run(async () => {
      const { error: failure, response } = await client.PUT(
        "/api/v1/lectures/{lecture_id}/materials/summary",
        { params: { path: { lecture_id: lectureId } }, body },
      );
      return response.ok ? undefined : (failure ?? {});
    });
    await queryClient.invalidateQueries({ queryKey: materialsKey(lectureId) });
    if (ok) setDraft(null);
  }

  if (draft) {
    return (
      <form
        className="flex flex-col gap-3"
        onSubmit={(event) => {
          event.preventDefault();
          void save();
        }}
      >
        {draft.map((point, index) => (
          <PointField
            key={point.id ?? `new-${index}`}
            point={point}
            index={index}
            onChange={(patch) =>
              setDraft(draft.map((p, i) => (i === index ? { ...p, ...patch } : p)))
            }
          />
        ))}
        <Button
          type="button"
          variant="outline"
          className="self-start"
          onClick={() => setDraft([...draft, { text: "", resolved: false, original: null }])}
        >
          {t("addPoint")}
        </Button>
        <div className="flex gap-2">
          <Button type="submit" disabled={pending}>
            {t("save")}
          </Button>
          <Button type="button" variant="outline" onClick={() => setDraft(null)}>
            {t("cancel")}
          </Button>
        </div>
        {error && <Alert tone="error">{te(error)}</Alert>}
      </form>
    );
  }
  return (
    <div className="flex flex-col gap-4">
      {view.can_edit && (
        <Button
          variant="outline"
          className="self-start"
          onClick={() =>
            setDraft(
              summary.content.points.map((point) => ({
                id: point.id,
                text: point.text,
                resolved: Boolean(point.resolved),
                original: point,
              })),
            )
          }
        >
          {t("editSummary")}
        </Button>
      )}
      <ul className="flex list-disc flex-col gap-2 ps-5">
        {summary.content.points.map((point) => (
          <li key={point.id}>
            {point.text}
            <Sources lectureId={lectureId} sources={point.sources ?? []} times={times} />
            {view.can_edit && isFlagged(point) && <Flag item={point} />}
          </li>
        ))}
      </ul>
    </div>
  );
}

function PointField({
  point,
  index,
  onChange,
}: {
  point: { text: string; resolved: boolean; original: Checked | null };
  index: number;
  onChange: (patch: { text?: string; resolved?: boolean }) => void;
}) {
  const t = useTranslations("materials");
  const id = useId();
  const doubted =
    point.original !== null && isFlagged(point.original) && point.text === point.original.text;
  return (
    <div
      className={`flex flex-col gap-1 ${doubted && !point.resolved ? "border-l-4 border-status-draft ps-2" : ""}`}
    >
      <label htmlFor={id} className="text-sm font-medium">
        {t("point", { number: index + 1 })}
      </label>
      <Textarea
        id={id}
        value={point.text}
        maxLength={4000}
        rows={2}
        onChange={(event) => onChange({ text: event.target.value })}
      />
      {point.original && doubted && (
        <>
          <Flag item={point.original} />
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={point.resolved}
              onChange={(event) => onChange({ resolved: event.target.checked })}
              className="size-4 accent-primary"
            />
            {t("keep")}
          </label>
        </>
      )}
    </div>
  );
}
