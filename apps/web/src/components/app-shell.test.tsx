import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { renderWithProviders } from "@/test/render";

import { AppShell } from "./app-shell";

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useRouter: () => ({ refresh: vi.fn() }),
}));

describe("AppShell", () => {
  it("offers a skip link as the first focusable element", async () => {
    renderWithProviders(<AppShell roles={[]}>content</AppShell>);

    await userEvent.tab();

    const skip = screen.getByRole("link", { name: "Skip to main content" });
    expect(skip).toHaveFocus();
    expect(skip).toHaveAttribute("href", "#main-content");
    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
  });

  it("has a labelled theme toggle", () => {
    renderWithProviders(<AppShell roles={[]}>content</AppShell>);

    expect(
      screen.getByRole("button", { name: /switch to (dark|light) theme/i }),
    ).toBeInTheDocument();
  });

  it("opens and closes the menu on narrow screens", async () => {
    renderWithProviders(<AppShell roles={["student"]}>content</AppShell>);

    const toggle = screen.getByRole("button", { name: "Open the menu" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(toggle);
    expect(screen.getByRole("button", { name: "Close the menu" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(screen.getAllByRole("link", { name: "My courses" }).length).toBeGreaterThan(1);
    await userEvent.keyboard("{Escape}");
    expect(screen.getByRole("button", { name: "Open the menu" })).toBeInTheDocument();
  });
});
