import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { Dashboard } from "@/components/dashboard/dashboard";
import { createMemoryStore } from "@/lib/auth/token-store";
import { fakeApi, ME_ADMIN, ME_STUDENT, problem } from "@/test/fake-api";
import { renderWithProviders } from "@/test/render";

import { Protected } from "./protected";

const router = vi.hoisted(() => ({ replace: vi.fn(), push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router, usePathname: () => "/" }));

const session = () => ({ accessToken: "a", refreshToken: "r", expiresAt: Date.now() + 3_600_000 });

beforeEach(() => router.replace.mockReset());

describe("Protected", () => {
  it("sends visitors without a session to /login", async () => {
    const api = fakeApi();
    renderWithProviders(<Protected>secret</Protected>, {
      auth: { store: createMemoryStore(), client: api.client },
    });
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/login"));
    expect(screen.queryByText("secret")).not.toBeInTheDocument();
    expect(api.calls).toHaveLength(0);
  });

  it("remembers a deep link for after sign-in", async () => {
    window.history.pushState({}, "", "/l/tok123");
    renderWithProviders(<Protected>secret</Protected>, {
      auth: { store: createMemoryStore(), client: fakeApi().client },
    });
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/login?next=%2Fl%2Ftok123"));
    window.history.pushState({}, "", "/");
  });

  it("hides admin pages from a student, like a missing page", async () => {
    const api = fakeApi({ "GET /api/v1/me": () => ({ body: ME_STUDENT }) });
    renderWithProviders(<Protected role="admin">admin only</Protected>, {
      auth: { store: createMemoryStore(session()), client: api.client },
    });
    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
    expect(screen.queryByText("admin only")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Users" })).not.toBeInTheDocument();
  });

  it("shows an admin the page and the admin navigation", async () => {
    const api = fakeApi({ "GET /api/v1/me": () => ({ body: ME_ADMIN }) });
    renderWithProviders(<Protected role="admin">admin only</Protected>, {
      auth: { store: createMemoryStore(session()), client: api.client },
    });
    expect(await screen.findByText("admin only")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Users" }).length).toBeGreaterThan(0);
  });

  it("shows a disabled account and lets the user sign out", async () => {
    const store = createMemoryStore(session());
    const api = fakeApi({
      "GET /api/v1/me": () => problem("account-disabled", 403),
      "POST /api/v1/auth/logout": () => ({ status: 204 }),
    });
    renderWithProviders(<Protected>page</Protected>, { auth: { store, client: api.client } });
    expect(await screen.findByRole("alert")).toHaveTextContent("This account is disabled.");
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(store.get()).toBeNull());
    expect(api.calls.some((c) => c.path === "/api/v1/auth/logout")).toBe(true);
  });
});

describe("Dashboard", () => {
  it("shows the student empty state", async () => {
    const api = fakeApi({
      "GET /api/v1/me": () => ({ body: ME_STUDENT }),
      "GET /api/v1/courses": () => ({ body: { items: [] } }),
    });
    renderWithProviders(
      <Protected>
        <Dashboard />
      </Protected>,
      { auth: { store: createMemoryStore(session()), client: api.client } },
    );
    expect(
      await screen.findByRole("heading", { name: "Welcome, Sam Student" }),
    ).toBeInTheDocument();
    expect(await screen.findByText("No courses yet")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Administration" })).not.toBeInTheDocument();
  });

  it("tells a user without roles to ask an admin", async () => {
    const api = fakeApi({ "GET /api/v1/me": () => ({ body: { ...ME_STUDENT, roles: [] } }) });
    renderWithProviders(
      <Protected>
        <Dashboard />
      </Protected>,
      { auth: { store: createMemoryStore(session()), client: api.client } },
    );
    expect(await screen.findByText(/no role yet/)).toBeInTheDocument();
  });
});
