import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { renderWithProviders } from "@/test/render";

import { AppShell } from "./app-shell";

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
});
