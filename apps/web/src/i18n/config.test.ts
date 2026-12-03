import { describe, expect, it } from "vitest";

import { matchAcceptLanguage } from "./config";

describe("matchAcceptLanguage", () => {
  it.each([
    [null, "en"],
    ["fr-FR,fr;q=0.9,en;q=0.8", "fr"],
    ["de-DE,en;q=0.5", "en"],
    ["ar,zh;q=0.9", "en"],
    ["en;q=0.2,fr;q=0.9", "fr"],
    ["fr;q=0,en", "en"],
  ])("maps %s to %s", (header, expected) => {
    expect(matchAcceptLanguage(header)).toBe(expected);
  });
});
