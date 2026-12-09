import { expect, type Page, test } from "@playwright/test";

import { accessToken, ADMIN_EMAIL, ADMIN_PASSWORD, API_URL, signIn } from "./support";

/**
 * Automated WCAG 2.2 AA smoke checks on every main screen (Milestone K audit).
 * It covers what a script can check reliably; docs/accessibility-audit.md lists the
 * manual checks (screen reader, zoom, keyboard flows) done for the pilot.
 */
async function audit(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const problems: string[] = [];
    const visible = (el: Element) => {
      const box = el.getBoundingClientRect();
      const style = getComputedStyle(el);
      return box.width > 0 && box.height > 0 && style.visibility !== "hidden";
    };
    const describe = (el: Element) =>
      `${el.tagName.toLowerCase()}${el.id ? `#${el.id}` : ""} "${(el.textContent ?? "").trim().slice(0, 40)}"`;

    // 1.3.1 / 2.4.6: one h1, no skipped heading levels.
    const headings = [...document.querySelectorAll("h1, h2, h3, h4, h5, h6")].filter(visible);
    const h1 = headings.filter((h) => h.tagName === "H1").length;
    if (h1 !== 1) problems.push(`expected one h1, found ${h1}`);
    let level = 0;
    for (const heading of headings) {
      const next = Number(heading.tagName[1]);
      if (level && next > level + 1)
        problems.push(`heading jumps to h${next}: ${describe(heading)}`);
      level = next;
    }

    // 4.1.2: every control has an accessible name.
    const controls = [
      ...document.querySelectorAll<HTMLElement>(
        "a[href], button, input:not([type=hidden]), select, textarea, [role=button], [role=link], [tabindex='0']",
      ),
    ].filter(visible);
    for (const el of controls) {
      const labelledBy = el.getAttribute("aria-labelledby");
      const named =
        el.getAttribute("aria-label")?.trim() ||
        (labelledBy &&
          labelledBy
            .split(" ")
            .map((id) => document.getElementById(id)?.textContent ?? "")
            .join("")
            .trim()) ||
        ("labels" in el && (el as HTMLInputElement).labels?.length) ||
        el.getAttribute("title") ||
        (el.textContent ?? "").trim() ||
        el.querySelector("img[alt]:not([alt=''])");
      if (!named) problems.push(`control without a name: ${describe(el)}`);
    }

    // 2.5.8: a target is 24x24 px, or a 24 px circle on its centre touches no other
    // target. Exempt: links inside a sentence, and chart bars (each chart has an
    // equivalent table view). A checkbox counts together with its label.
    const targets = controls.filter(
      (el) =>
        !el.closest("svg") &&
        !(el.tagName === "A" && getComputedStyle(el).display === "inline") &&
        !el.classList.contains("sr-only"),
    );
    const area = (el: HTMLElement) => {
      const rects = [el, ...((el as HTMLInputElement).labels ?? [])].map((x) =>
        x.getBoundingClientRect(),
      );
      const left = Math.min(...rects.map((r) => r.left));
      const top = Math.min(...rects.map((r) => r.top));
      const right = Math.max(...rects.map((r) => r.right));
      const bottom = Math.max(...rects.map((r) => r.bottom));
      return { left, top, right, bottom, width: right - left, height: bottom - top };
    };
    const boxes = targets.map((el) => ({ el, box: area(el) }));
    for (const { el, box } of boxes) {
      if (box.width >= 24 && box.height >= 24) continue;
      const cx = (box.left + box.right) / 2;
      const cy = (box.top + box.bottom) / 2;
      const crowded = boxes.some(({ el: other, box: o }) => {
        if (other === el || other.contains(el) || el.contains(other)) return false;
        const dx = Math.max(o.left - cx, 0, cx - o.right);
        const dy = Math.max(o.top - cy, 0, cy - o.bottom);
        return Math.hypot(dx, dy) < 12;
      });
      if (crowded) {
        problems.push(
          `target smaller than 24px and crowded (${Math.round(box.width)}x${Math.round(box.height)}): ${describe(el)}`,
        );
      }
    }

    // 1.1.1: images have a text alternative (empty for decoration).
    for (const img of document.querySelectorAll("img:not([alt])")) {
      problems.push(`image without alt: ${describe(img)}`);
    }
    // 3.1.1: the page language is set.
    if (!document.documentElement.lang) problems.push("html has no lang");
    return problems;
  });
}

async function overflowing(page: Page): Promise<string[]> {
  // 1.4.10: no horizontal scrolling of the page at 320 CSS pixels. Wide data tables
  // may scroll inside their own container.
  return page.evaluate(() => {
    if (document.documentElement.scrollWidth <= window.innerWidth + 1) return [];
    const scrolls = (el: Element | null): boolean => {
      for (let node = el?.parentElement; node; node = node.parentElement) {
        if (["auto", "scroll"].includes(getComputedStyle(node).overflowX)) return true;
      }
      return false;
    };
    return [...document.body.querySelectorAll("*")]
      .filter((el) => el.getBoundingClientRect().right > window.innerWidth + 1 && !scrolls(el))
      .filter(
        (el) =>
          ![...el.children].some(
            (child) => child.getBoundingClientRect().right > window.innerWidth + 1,
          ),
      )
      .slice(0, 5)
      .map(
        (el) =>
          `overflows at 320px: ${el.tagName.toLowerCase()}.${String(el.className).slice(0, 60)} "${(el.textContent ?? "").trim().slice(0, 30)}"`,
      );
  });
}

test("main screens pass the automated accessibility checks", async ({ page }) => {
  test.skip(!ADMIN_PASSWORD, "E2E_ADMIN_PASSWORD is not set (seed the admin first)");
  test.setTimeout(180_000);
  await signIn(page, ADMIN_EMAIL, ADMIN_PASSWORD);
  const headers = { Authorization: `Bearer ${await accessToken(page)}` };
  const created = await page.request.post(`${API_URL}/api/v1/courses`, {
    headers,
    data: { title: `Audit course ${Date.now()}` },
  });
  const course = (await created.json()) as { id: string };
  const lecture = await page.request.post(`${API_URL}/api/v1/courses/${course.id}/lectures`, {
    headers,
    data: {
      title: "Audit lecture",
      source_language: "en",
      scheduled_start: "2030-01-07T09:00:00Z",
    },
  });
  const lectureId = ((await lecture.json()) as { id: string }).id;

  const screens = [
    "/",
    "/courses",
    `/courses/${course.id}`,
    `/courses/${course.id}/analytics`,
    `/courses/${course.id}/lectures/new`,
    `/lectures/${lectureId}`,
    `/lectures/${lectureId}/edit`,
    `/lectures/${lectureId}/transcript`,
    `/lectures/${lectureId}/materials`,
    "/activity",
    "/recorder",
    "/settings",
    "/admin/users",
    "/admin/courses",
    "/admin/analytics",
    "/admin/audit-log",
  ];
  const failures: Record<string, string[]> = {};
  for (const path of screens) {
    for (const width of [1280, 320]) {
      await page.setViewportSize({ width, height: 900 });
      await page.goto(path);
      await page.getByRole("heading", { level: 1 }).first().waitFor({ timeout: 30_000 });
      await page.waitForLoadState("networkidle");
      const problems = width === 1280 ? await audit(page) : [];
      problems.push(...(await overflowing(page)));
      if (problems.length) failures[`${path} @${width}`] = problems;
    }
  }
  expect(failures).toEqual({});

  for (const path of ["/login", "/signup", "/forgot-password"]) {
    const context = await page.context().browser()!.newContext();
    const anonymous = await context.newPage();
    await anonymous.goto(path);
    await anonymous.getByRole("heading", { level: 1 }).waitFor();
    expect({ path, problems: await audit(anonymous) }).toEqual({ path, problems: [] });
    await context.close();
  }
});
