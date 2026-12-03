import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { renderWithProviders } from "@/test/render";

import { Sidebar } from "./sidebar";

describe("Sidebar", () => {
  it("renders an empty, labelled navigation without roles", () => {
    renderWithProviders(<Sidebar roles={[]} />);

    const nav = screen.getByRole("navigation", { name: "Main navigation" });
    expect(within(nav).queryAllByRole("link")).toHaveLength(0);
  });

  it("renders the teacher entries as links", () => {
    renderWithProviders(<Sidebar roles={["teacher"]} />);

    const links = screen.getAllByRole("link").map((link) => link.textContent);
    expect(links).toEqual(["Home", "My courses", "Review queue", "Recorder", "Settings"]);
    expect(screen.getByRole("link", { name: "Recorder" })).toHaveAttribute("href", "/recorder");
  });
});
