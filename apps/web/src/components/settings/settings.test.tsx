import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { createMemoryStore } from "@/lib/auth/token-store";
import { ME_ADMIN, ME_STUDENT, fakeApi, problem } from "@/test/fake-api";
import { renderWithProviders } from "@/test/render";

import { SettingsSections } from "./settings-sections";

const router = vi.hoisted(() => ({ replace: vi.fn(), push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router, usePathname: () => "/" }));

function setup(routes: Parameters<typeof fakeApi>[0]) {
  const api = fakeApi(routes);
  const store = createMemoryStore({
    accessToken: "token",
    refreshToken: "r",
    expiresAt: Date.now() + 3_600_000,
  });
  renderWithProviders(<SettingsSections />, { auth: { store, client: api.client } });
  return { api, store };
}

afterEach(() => {
  router.replace.mockReset();
});

describe("SettingsSections", () => {
  it("deletes my account after my password, then signs me out", async () => {
    const { api, store } = setup({
      "GET /api/v1/me": () => ({ body: ME_STUDENT }),
      "DELETE /api/v1/me": (call) =>
        (call.body as { password: string }).password === "right"
          ? { status: 204 }
          : problem("wrong-password", 403),
    });

    await userEvent.click(await screen.findByRole("button", { name: "Delete my account…" }));
    expect(screen.queryByText("Data retention")).not.toBeInTheDocument(); // admins only
    const password = screen.getByLabelText("Password");
    expect(password).toHaveFocus();
    await userEvent.type(password, "wrong");
    await userEvent.click(screen.getByRole("button", { name: "Delete my account permanently" }));
    expect(await screen.findByText("The password is incorrect.")).toBeInTheDocument();
    expect(store.get()).not.toBeNull();

    await userEvent.clear(password);
    await userEvent.type(password, "right");
    await userEvent.click(screen.getByRole("button", { name: "Delete my account permanently" }));

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/login?deleted=1"));
    expect(store.get()).toBeNull();
    expect(api.calls.filter((call) => call.method === "DELETE")).toHaveLength(2);
  });

  it("lets admins change the retention periods", async () => {
    let saved: unknown;
    setup({
      "GET /api/v1/me": () => ({ body: ME_ADMIN }),
      "GET /api/v1/admin/settings/retention": () => ({
        body: { audio_days: 90, events_months: 13 },
      }),
      "PUT /api/v1/admin/settings/retention": (call) => {
        saved = call.body;
        return { body: call.body };
      },
    });

    const audio = await screen.findByLabelText("Keep lecture audio (days)");
    expect(audio).toHaveValue(90);
    await userEvent.clear(audio);
    await userEvent.type(audio, "30");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("Retention settings saved.")).toBeInTheDocument();
    expect(saved).toEqual({ audio_days: 30, events_months: 13 });
  });
});
