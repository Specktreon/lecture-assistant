import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { renderWithProviders } from "@/test/render";

import { LanguageSwitch } from "./language-switch";

const router = { refresh: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

describe("LanguageSwitch", () => {
  afterEach(() => {
    document.cookie = "NEXT_LOCALE=; path=/; max-age=0";
  });

  it("switches the interface to French and reloads the page data", async () => {
    renderWithProviders(<LanguageSwitch />);

    await userEvent.click(screen.getByRole("button", { name: "Switch the interface to French" }));

    expect(document.cookie).toContain("NEXT_LOCALE=fr");
    expect(router.refresh).toHaveBeenCalled();
  });
});
