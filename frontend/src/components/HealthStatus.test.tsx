import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { HealthStatus } from "./HealthStatus";

function renderWithClient() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <HealthStatus />
    </QueryClientProvider>,
  );
}

function mockFetch(response: Response) {
  vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(response)));
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("HealthStatus", () => {
  it("shows the backend version when healthy", async () => {
    mockFetch(
      Response.json({ status: "ok", version: "0.1.0", server_time: "2026-01-01T00:00:00Z" }),
    );
    renderWithClient();

    expect(await screen.findByText("Backend ok · v0.1.0")).toBeInTheDocument();
  });

  it("shows an error when the backend is down", async () => {
    mockFetch(new Response("boom", { status: 503 }));
    renderWithClient();

    expect(await screen.findByText("Backend unreachable")).toBeInTheDocument();
  });
});
