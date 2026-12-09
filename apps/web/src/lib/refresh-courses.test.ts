import { QueryClient, QueryObserver } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import { refreshCourses } from "./courses";

describe("refreshCourses", () => {
  it("does not keep a first load that started before the change", async () => {
    const client = new QueryClient();
    let calls = 0;
    const releases: (() => void)[] = [];
    const observer = new QueryObserver(client, {
      queryKey: ["courses", "list", "active"],
      queryFn: async ({ signal }) => {
        calls += 1;
        const snapshot = calls === 1 ? ["old"] : ["old", "new"];
        await new Promise<void>((resolve, reject) => {
          releases.push(resolve);
          signal.addEventListener("abort", () => reject(new Error("aborted")));
        });
        return snapshot;
      },
    });
    const unsubscribe = observer.subscribe(() => {});
    await Promise.resolve();
    expect(calls).toBe(1); // the first load is in flight

    const refreshed = refreshCourses(client);
    await new Promise((resolve) => setTimeout(resolve, 0));
    releases.forEach((release) => release());
    await refreshed;

    expect(client.getQueryData(["courses", "list", "active"])).toEqual(["old", "new"]);
    unsubscribe();
  });
});
