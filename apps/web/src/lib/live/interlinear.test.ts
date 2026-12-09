import { describe, expect, it } from "vitest";

import { interlinear, sameLanguage } from "./interlinear";

const lines = [0, 1, 2, 3, 4].map((seq) => ({ seq }));

describe("interlinear", () => {
  it("groups lines under the sentences that cover them", () => {
    const groups = interlinear(
      lines,
      [
        { seq_from: 0, seq_to: 1, lang: "en", text: "First." },
        { seq_from: 3, seq_to: 4, lang: "en", text: "Second." },
      ],
      [2],
    );
    expect(
      groups.map((group) => [
        group.translation?.text ?? null,
        group.failed,
        group.lines.map((line) => line.seq),
      ]),
    ).toEqual([
      ["First.", false, [0, 1]],
      [null, true, [2]],
      ["Second.", false, [3, 4]],
    ]);
  });

  it("leaves every line alone without translations", () => {
    expect(interlinear(lines, []).map((group) => group.lines.length)).toEqual([1, 1, 1, 1, 1]);
  });

  it("compares base languages", () => {
    expect(sameLanguage("fr-FR", "fr")).toBe(true);
    expect(sameLanguage("zh-Hans", "en")).toBe(false);
  });
});
