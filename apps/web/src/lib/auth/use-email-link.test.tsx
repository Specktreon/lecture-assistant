import { render, screen } from "@testing-library/react";
import { StrictMode } from "react";
import { describe, expect, it } from "vitest";

import { useEmailLink } from "./use-email-link";

function Probe() {
  const link = useEmailLink();
  if (!link) return <p>waiting</p>;
  return (
    <p>
      {link.hash.kind}:{link.query.get("token") ?? "-"}
    </p>
  );
}

describe("useEmailLink", () => {
  it("keeps the session under StrictMode's double effects and clears the fragment", async () => {
    window.history.replaceState(
      null,
      "",
      "/accept-invite?token=t1#access_token=a&refresh_token=r&expires_in=60",
    );
    render(
      <StrictMode>
        <Probe />
      </StrictMode>,
    );
    expect(await screen.findByText("session:t1")).toBeInTheDocument();
    expect(window.location.hash).toBe("");
  });

  it("does not reuse an old link on a later visit", async () => {
    window.history.replaceState(
      null,
      "",
      "/accept-invite?token=t1#access_token=a&refresh_token=r&expires_in=60",
    );
    const first = render(<Probe />);
    await screen.findByText("session:t1");
    first.unmount();
    await new Promise((resolve) => setTimeout(resolve, 0));
    render(<Probe />);
    expect(await screen.findByText("none:t1")).toBeInTheDocument();
  });
});
