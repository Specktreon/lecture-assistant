import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { createMemoryStore } from "@/lib/auth/token-store";
import { COURSE_ID, course } from "@/test/course-fixtures";
import { fakeApi, ME_ADMIN } from "@/test/fake-api";
import { renderWithProviders } from "@/test/render";

import { CoursesAdmin } from "./courses-admin";

const session = () => ({ accessToken: "a", refreshToken: "r", expiresAt: Date.now() + 3_600_000 });
const ADMIN_VIEW = {
  viewer: { is_teacher: false, is_enrolled: false, can_manage: true, is_admin: true },
  join_code: "ABCD2345",
  join_enabled: true,
  student_count: 0,
  teachers: [],
};
const TEACHER = {
  id: "00000000-0000-4000-8000-0000000000bb",
  email: "tina@example.com",
  full_name: "Tina Teacher",
  status: "active",
  roles: ["teacher"],
  created_at: "2026-12-01T10:00:00Z",
  last_login_at: null,
};

function setup() {
  const api = fakeApi({
    "GET /api/v1/me": () => ({ body: ME_ADMIN }),
    "GET /api/v1/courses": () => ({ body: { items: [course(ADMIN_VIEW)] } }),
    "GET /api/v1/admin/users": () => ({ body: { items: [TEACHER], total: 1 } }),
    "POST /api/v1/courses": () => ({
      status: 201,
      body: course({ ...ADMIN_VIEW, title: "Physique", join_code: "WXYZ6789" }),
    }),
    [`PUT /api/v1/courses/${COURSE_ID}/teachers/${TEACHER.id}`]: () => ({
      body: course(ADMIN_VIEW),
    }),
    [`PATCH /api/v1/courses/${COURSE_ID}`]: () => ({ body: course(ADMIN_VIEW) }),
  });
  renderWithProviders(<CoursesAdmin />, {
    auth: { store: createMemoryStore(session()), client: api.client },
  });
  return api;
}

describe("CoursesAdmin", () => {
  it("creates a course and shows its join code", async () => {
    const api = setup();
    await userEvent.click(await screen.findByRole("button", { name: "Create course" }));
    expect(await screen.findByText("Enter a title.")).toBeInTheDocument();
    expect(api.calls.some((c) => c.method === "POST")).toBe(false);

    await userEvent.type(screen.getByLabelText("Title"), "Physique");
    await userEvent.click(screen.getByRole("button", { name: "Create course" }));
    expect(await screen.findByText("Created Physique. Join code: WXYZ-6789.")).toBeInTheDocument();
  });

  it("assigns a teacher and archives a course", async () => {
    const api = setup();
    const row = (await screen.findByRole("link", { name: "Algèbre linéaire" })).closest("li");
    if (!row) throw new Error("row missing");
    await within(row).findByRole("option", { name: "Tina Teacher" });
    await userEvent.selectOptions(within(row).getByLabelText("Role in the course"), "assistant");
    await userEvent.click(within(row).getByRole("button", { name: "Assign" }));
    await userEvent.click(within(row).getByRole("button", { name: "Archive Algèbre linéaire" }));

    await waitFor(() => {
      const put = api.calls.find((c) => c.method === "PUT");
      expect(put?.body).toEqual({ role: "assistant" });
      const patch = api.calls.find((c) => c.method === "PATCH");
      expect(patch?.body).toEqual({ status: "archived" });
    });
    expect(api.calls.some((c) => c.path.includes("role=teacher"))).toBe(true);
  });
});
