import { describe, expect, it, vi } from "vitest";

import { createApiClient } from "./index";

describe("createApiClient", () => {
  it("calls /healthz on the configured base URL and returns typed data", async () => {
    const fetchMock = vi.fn<typeof fetch>(async () =>
      Response.json({ status: "ok", service: "api", version: "0.1.0" }),
    );
    const client = createApiClient("http://api.test", { fetch: fetchMock });

    const { data, error } = await client.GET("/healthz");

    expect(error).toBeUndefined();
    expect(data?.status).toBe("ok");
    const request = fetchMock.mock.calls[0]?.[0] as Request;
    expect(request.url).toBe("http://api.test/healthz");
  });
});
