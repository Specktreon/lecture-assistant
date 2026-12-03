import { createApiClient } from "@lecture-assistant/api-client";
import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { renderWithProviders } from "@/test/render";

import { ApiStatus } from "./api-status";

function clientReturning(response: () => Promise<Response>) {
  return createApiClient("http://api.test", { fetch: vi.fn<typeof fetch>(response) });
}

describe("ApiStatus", () => {
  it("shows online when /healthz answers ok", async () => {
    const client = clientReturning(async () =>
      Response.json({ status: "ok", service: "api", version: "0.1.0" }),
    );

    renderWithProviders(<ApiStatus client={client} />);

    expect(await screen.findByText("API online")).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "API status" })).toBeInTheDocument();
  });

  it("shows unreachable when the request fails", async () => {
    const client = clientReturning(async () => {
      throw new TypeError("network down");
    });

    renderWithProviders(<ApiStatus client={client} />);

    expect(await screen.findByText("API unreachable")).toBeInTheDocument();
  });

  it("shows unreachable on a problem+json error", async () => {
    const client = clientReturning(
      async () =>
        new Response(JSON.stringify({ title: "Internal server error", status: 500 }), {
          status: 500,
          headers: { "Content-Type": "application/problem+json" },
        }),
    );

    renderWithProviders(<ApiStatus client={client} />);

    expect(await screen.findByText("API unreachable")).toBeInTheDocument();
  });
});
