// @vitest-environment node
import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import { contrastRatio, readTokens } from "./contrast";

const css = readFileSync(new URL("../app/globals.css", import.meta.url), "utf8");

/** [foreground token, background token] pairs used for text: WCAG 1.4.3 needs 4.5:1. */
const TEXT_PAIRS: [string, string][] = [
  ["foreground", "background"],
  ["muted-foreground", "background"],
  ["muted-foreground", "muted"],
  ["card-foreground", "card"],
  ["primary-foreground", "primary"],
  ["primary", "background"],
  ["accent-foreground", "accent"],
  ["destructive-foreground", "destructive"],
  ["sidebar-foreground", "sidebar"],
  ["muted-foreground", "sidebar"],
  ["status-live", "background"],
  ["status-draft", "status-draft-bg"],
  ["status-approved", "status-approved-bg"],
];

/** Focus indicators and input borders against the page: WCAG 1.4.11 needs 3:1. */
const UI_PAIRS: [string, string][] = [
  ["ring", "background"],
  ["ring", "sidebar"],
  ["input", "background"],
  ["chart", "background"],
  ["chart", "card"],
];

describe.each([":root", ".dark"])("design tokens in %s", (selector) => {
  const tokens = readTokens(css, selector);
  const color = (name: string) => {
    const value = tokens[name];
    if (!value) throw new Error(`Missing token --${name} in ${selector}`);
    return value;
  };

  it.each(TEXT_PAIRS)("%s on %s reaches 4.5:1", (fg, bg) => {
    expect(contrastRatio(color(fg), color(bg))).toBeGreaterThanOrEqual(4.5);
  });

  it.each(UI_PAIRS)("%s against %s reaches 3:1", (fg, bg) => {
    expect(contrastRatio(color(fg), color(bg))).toBeGreaterThanOrEqual(3);
  });
});

describe("contrastRatio", () => {
  it("returns 21 for black on white", () => {
    expect(contrastRatio("#000000", "#ffffff")).toBeCloseTo(21, 5);
  });
});
