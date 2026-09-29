import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { mockApi, renderRoute } from "../test-utils";
import { IngestControl } from "./IngestControl";

afterEach(() => {
  vi.unstubAllGlobals();
});

const HOUR = 3_600_000;

function run(status: string, hoursAgo: number, error: string | null = null) {
  return {
    id: 1,
    source: "reed",
    search: "python-uk",
    trigger: "scheduler",
    status,
    started_at: new Date(Date.now() - hoursAgo * HOUR).toISOString(),
    finished_at: null,
    fetched: 0,
    new: 0,
    merged: 0,
    updated: 0,
    errors: status === "failed" ? 1 : 0,
    error_message: error,
  };
}

describe("IngestControl", () => {
  it("shows the last and next fetch", async () => {
    mockApi({
      "GET /ingest/runs": () => ({
        running: false,
        next_scheduled_run: new Date(Date.now() + 3 * HOUR).toISOString(),
        runs: [run("succeeded", 30)],
      }),
    });
    renderRoute(<IngestControl />);

    expect(await screen.findByText("Fetched yesterday · next in 3h")).toBeInTheDocument();
  });

  it("flags a failed last fetch with the error", async () => {
    mockApi({
      "GET /ingest/runs": () => ({
        running: false,
        next_scheduled_run: null,
        runs: [run("failed", 0, "SourceError: Adzuna returned HTTP 429")],
      }),
    });
    renderRoute(<IngestControl />);

    const status = await screen.findByText("Fetched today (failed)");
    expect(status).toHaveAttribute("title", "Last fetch failed: SourceError: Adzuna returned HTTP 429");
  });

  it("starts a fetch and disables the button while running", async () => {
    let running = false;
    const requests = mockApi({
      "GET /ingest/runs": () => ({ running, next_scheduled_run: null, runs: [] }),
      "POST /ingest/run": () => {
        running = true;
        return { sources: ["reed", "adzuna"] };
      },
    });
    renderRoute(<IngestControl />);
    const button = await screen.findByRole("button", { name: "Fetch now" });
    expect(screen.getByText("Never fetched")).toBeInTheDocument();

    fireEvent.click(button);

    await waitFor(() => {
      expect(screen.getByText("Fetching jobs…")).toBeInTheDocument();
    });
    expect(button).toBeDisabled();
    expect(requests.find((r) => r.method === "POST")?.body).toEqual({});
  });
});
