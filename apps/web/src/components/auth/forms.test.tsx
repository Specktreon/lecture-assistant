import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createMemoryStore } from "@/lib/auth/token-store";
import { fakeApi, ME_STUDENT, problem } from "@/test/fake-api";
import { renderWithProviders } from "@/test/render";

import { AcceptInviteForm, LoginForm, ResetPasswordForm, SignUpForm } from "./forms";

const router = vi.hoisted(() => ({ replace: vi.fn(), push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router, usePathname: () => "/" }));

const TOKENS = { access_token: "a", refresh_token: "r", expires_in: 3600, token_type: "bearer" };

beforeEach(() => {
  router.replace.mockReset();
  router.push.mockReset();
  window.history.replaceState(null, "", "/");
});

function setup(routes: Parameters<typeof fakeApi>[0]) {
  const api = fakeApi(routes);
  const store = createMemoryStore();
  return { api, store, auth: { store, client: api.client } };
}

describe("LoginForm", () => {
  it("signs in and opens the dashboard", async () => {
    const { api, store, auth } = setup({ "POST /api/v1/auth/login": () => ({ body: TOKENS }) });
    renderWithProviders(<LoginForm />, { auth });
    await userEvent.type(screen.getByLabelText("Email"), "student@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "correct horse");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/"));
    expect(store.get()?.accessToken).toBe("a");
    expect(api.calls[0]?.body).toEqual({ email: "student@example.com", password: "correct horse" });
  });

  it("shows the API error and stays signed out", async () => {
    const { store, auth } = setup({
      "POST /api/v1/auth/login": () => problem("invalid-credentials", 401),
    });
    renderWithProviders(<LoginForm />, { auth });
    await userEvent.type(screen.getByLabelText("Email"), "student@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "wrong password");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Email or password is incorrect.");
    expect(store.get()).toBeNull();
  });

  it("explains an unverified email", async () => {
    const { auth } = setup({
      "POST /api/v1/auth/login": () => problem("email-not-confirmed", 403),
    });
    renderWithProviders(<LoginForm />, { auth });
    await userEvent.type(screen.getByLabelText("Email"), "student@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "whatever12");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Verify your email address first");
  });
});

describe("SignUpForm", () => {
  it("checks the password length before calling the API", async () => {
    const { api, auth } = setup({});
    renderWithProviders(<SignUpForm />, { auth });
    await userEvent.type(screen.getByLabelText("Full name"), "Sam");
    await userEvent.type(screen.getByLabelText("Email"), "sam@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "short");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(screen.getByText("Use at least 10 characters.")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toHaveAttribute("aria-invalid", "true");
    expect(api.calls).toHaveLength(0);
  });

  it("registers and shows the verify-email page", async () => {
    const { api, auth } = setup({
      "POST /api/v1/auth/signup": () => ({ status: 202, body: { status: "accepted" } }),
    });
    renderWithProviders(<SignUpForm />, { auth });
    await userEvent.type(screen.getByLabelText("Full name"), "Sam Student");
    await userEvent.type(screen.getByLabelText("Email"), "sam@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "long enough pw");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/verify-email"));
    expect(api.calls[0]?.body).toMatchObject({ full_name: "Sam Student" });
  });
});

describe("email-link forms", () => {
  it("reset sends the recovery token and clears it from the address bar", async () => {
    window.history.replaceState(
      null,
      "",
      "/reset-password#access_token=rec&refresh_token=r&expires_in=600&type=recovery",
    );
    const { api, store, auth } = setup({
      "POST /api/v1/auth/password/reset": () => ({ status: 204 }),
    });
    renderWithProviders(<ResetPasswordForm />, { auth });
    await userEvent.type(await screen.findByLabelText("New password"), "a new password");
    expect(window.location.hash).toBe("");
    await userEvent.click(screen.getByRole("button", { name: "Save password" }));
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/"));
    expect(api.calls[0]?.headers.get("Authorization")).toBe("Bearer rec");
    expect(store.get()?.accessToken).toBe("rec");
  });

  it("reset without a session shows the link problem", async () => {
    window.history.replaceState(
      null,
      "",
      "/reset-password#error=access_denied&error_code=otp_expired",
    );
    const { auth } = setup({});
    renderWithProviders(<ResetPasswordForm />, { auth });
    expect(await screen.findByRole("alert")).toHaveTextContent("This link has expired");
  });

  it("accept-invite posts the invitation token, name and password", async () => {
    window.history.replaceState(
      null,
      "",
      "/accept-invite?token=inv123#access_token=inv&refresh_token=r&expires_in=600&type=invite",
    );
    const { api, auth } = setup({
      "POST /api/v1/invitations/accept": () => ({ body: { ...ME_STUDENT, roles: ["teacher"] } }),
    });
    renderWithProviders(<AcceptInviteForm />, { auth });
    await userEvent.type(await screen.findByLabelText("Full name"), "Tess Teacher");
    await userEvent.type(screen.getByLabelText("Password"), "teacher password");
    await userEvent.click(screen.getByRole("button", { name: "Activate account" }));
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/"));
    expect(api.calls[0]?.body).toEqual({
      token: "inv123",
      full_name: "Tess Teacher",
      password: "teacher password",
    });
  });

  it("accept-invite without the token is invalid", async () => {
    window.history.replaceState(
      null,
      "",
      "/accept-invite#access_token=inv&refresh_token=r&expires_in=600",
    );
    const { auth } = setup({});
    renderWithProviders(<AcceptInviteForm />, { auth });
    expect(await screen.findByRole("alert")).toHaveTextContent("This link is not valid.");
  });
});
