import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { createMemoryStore } from "@/lib/auth/token-store";
import { fakeApi, ME_ADMIN, problem } from "@/test/fake-api";
import { renderWithProviders } from "@/test/render";

import { UsersAdmin } from "./users-admin";

const session = () => ({ accessToken: "a", refreshToken: "r", expiresAt: Date.now() + 3_600_000 });

const STUDENT = {
  id: "00000000-0000-4000-8000-0000000000aa",
  email: "sam@example.com",
  full_name: "Sam Student",
  status: "active",
  roles: ["student"],
  created_at: "2026-12-01T10:00:00Z",
  last_login_at: null,
};
const ADMIN_ROW = {
  ...STUDENT,
  id: ME_ADMIN.id,
  email: ME_ADMIN.email,
  full_name: "Ada Admin",
  roles: ["admin"],
};

function setup(extra: Parameters<typeof fakeApi>[0] = {}) {
  const api = fakeApi({
    "GET /api/v1/me": () => ({ body: ME_ADMIN }),
    "GET /api/v1/admin/users": () => ({ body: { items: [ADMIN_ROW, STUDENT], total: 2 } }),
    "GET /api/v1/admin/invitations": () => ({ body: { items: [] } }),
    ...extra,
  });
  renderWithProviders(<UsersAdmin />, {
    auth: { store: createMemoryStore(session()), client: api.client },
  });
  return api;
}

describe("UsersAdmin", () => {
  it("lists users with their roles and filters by role", async () => {
    const api = setup();
    expect(await screen.findByText("sam@example.com")).toBeInTheDocument();
    expect(screen.getByText("2 users")).toBeInTheDocument();
    const search = screen.getByRole("search");
    await userEvent.selectOptions(within(search).getByLabelText("Role"), "teacher");
    await userEvent.click(within(search).getByRole("button", { name: "Filter" }));
    await waitFor(() => expect(api.calls.some((c) => c.path.includes("role=teacher"))).toBe(true));
  });

  it("grants and revokes roles", async () => {
    const api = setup();
    api.routes[`PUT /api/v1/admin/users/${STUDENT.id}/roles/teacher`] = () => ({ body: STUDENT });
    api.routes[`DELETE /api/v1/admin/users/${STUDENT.id}/roles/student`] = () => ({
      body: STUDENT,
    });

    const row = (await screen.findByText("sam@example.com")).closest("tr");
    if (!row) throw new Error("row missing");
    await userEvent.selectOptions(
      within(row).getByLabelText("Role to give Sam Student"),
      "teacher",
    );
    await userEvent.click(within(row).getByRole("button", { name: "Add role" }));
    await userEvent.click(
      within(row).getByRole("button", { name: "Remove role Student from Sam Student" }),
    );
    await waitFor(() =>
      expect(api.calls.map((c) => `${c.method} ${c.path}`)).toEqual(
        expect.arrayContaining([
          `PUT /api/v1/admin/users/${STUDENT.id}/roles/teacher`,
          `DELETE /api/v1/admin/users/${STUDENT.id}/roles/student`,
        ]),
      ),
    );
  });

  it("does not offer disabling yourself and shows self-lockout errors", async () => {
    const api = setup();
    api.routes[`DELETE /api/v1/admin/users/${ME_ADMIN.id}/roles/admin`] = () =>
      problem("self-lockout", 409);
    await screen.findByText("sam@example.com");
    expect(screen.queryByRole("button", { name: "Disable Ada Admin" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Disable Sam Student" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Remove role Admin from Ada Admin" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "You cannot remove your own last admin role",
    );
  });

  it("sends an invitation", async () => {
    const api = setup({
      "POST /api/v1/admin/invitations": () => ({
        status: 201,
        body: {
          id: "00000000-0000-4000-8000-0000000000ff",
          email: "tess@example.com",
          role: "teacher",
          status: "pending",
          invited_by: ME_ADMIN.id,
          created_at: "2026-12-05T10:00:00Z",
          expires_at: "2026-12-12T10:00:00Z",
          accepted_at: null,
        },
      }),
    });
    await screen.findByText("sam@example.com");
    const invite = screen.getByRole("region", { name: "Invite a teacher or admin" });
    await userEvent.type(within(invite).getByLabelText("Email"), "tess@example.com");
    await userEvent.click(within(invite).getByRole("button", { name: "Send invitation" }));
    expect(await screen.findByText("Invitation sent to tess@example.com.")).toBeInTheDocument();
    expect(api.calls.find((c) => c.method === "POST")?.body).toEqual({
      email: "tess@example.com",
      role: "teacher",
    });
  });
});
