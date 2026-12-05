import { describe, expect, it } from "vitest";

import { NAV_ITEMS, navForRoles } from "./navigation";

const keysFor = (...roles: Parameters<typeof navForRoles>[0]) =>
  navForRoles(roles).map((item) => item.key);

describe("navForRoles", () => {
  it("shows nothing without roles", () => {
    expect(keysFor()).toEqual([]);
  });

  it("matches the student sidebar from the blueprint", () => {
    expect(keysFor("student")).toEqual([
      "home",
      "myCourses",
      "flashcards",
      "myActivity",
      "settings",
    ]);
  });

  it("matches the teacher sidebar from the blueprint", () => {
    expect(keysFor("teacher")).toEqual([
      "home",
      "myCourses",
      "reviewQueue",
      "recorder",
      "settings",
    ]);
  });

  it("gives admins everything", () => {
    expect(keysFor("admin")).toHaveLength(NAV_ITEMS.length);
    expect(keysFor("admin")).toContain("users");
  });

  it("merges several roles without duplicates", () => {
    const keys = keysFor("student", "teacher");
    expect(new Set(keys).size).toBe(keys.length);
    expect(keys).toEqual(expect.arrayContaining(["flashcards", "recorder"]));
    expect(keys).not.toContain("users");
  });
});
