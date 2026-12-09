import type { TranslationOut } from "@lecture-assistant/api-client";

interface Line {
  seq: number;
}

export interface LineGroup<T extends Line> {
  /** The translated sentence covering these lines, if there is one yet. */
  translation: TranslationOut | null;
  /** The sentence starting here could not be translated. */
  failed: boolean;
  lines: T[];
}

/**
 * Group transcript lines under the translated sentences that cover them (ADR 0025).
 * A sentence spans lines `seq_from..seq_to`; lines it does not cover stand alone.
 */
export function interlinear<T extends Line>(
  lines: T[],
  translations: TranslationOut[],
  failed: Iterable<number> = [],
): LineGroup<T>[] {
  const byStart = new Map(translations.map((unit) => [unit.seq_from, unit]));
  const failures = new Set(failed);
  const groups: LineGroup<T>[] = [];
  let open: LineGroup<T> | null = null;
  for (const line of lines) {
    if (open?.translation && line.seq <= open.translation.seq_to) {
      open.lines.push(line);
      continue;
    }
    open = {
      translation: byStart.get(line.seq) ?? null,
      failed: failures.has(line.seq),
      lines: [line],
    };
    groups.push(open);
  }
  return groups;
}

/** Whether two language tags share a base language (`fr-FR` and `fr`). */
export function sameLanguage(a: string, b: string): boolean {
  const base = (code: string) => code.toLowerCase().split("-")[0];
  return base(a) === base(b);
}
