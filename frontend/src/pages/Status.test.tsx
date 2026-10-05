import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { SourceHealth, SystemStatus } from "../api/types";
import { mockApi, renderRoute } from "../test-utils";
import { Status } from "./Status";

const HOUR = 3_600_000;
const ago = (hours: number) => new Date(Date.now() - hours * HOUR).toISOString();

function source(overrides: Partial<SourceHealth>): SourceHealth {
  return {
    name: "reed",
    state: "ok",
    problem: null,
    last_run_at: ago(2),
    last_status: "succeeded",
    last_error: null,
    last_success_at: ago(2),
    consecutive_failures: 0,
    backoff_until: null,
    runs_7d: 20,
    failed_7d: 0,
    fetched_7d: 300,
    new_7d: 41,
    ...overrides,
  };
}

const STATUS: SystemStatus = {
  sources: [
    source({}),
    source({
      name: "adzuna",
      state: "backing_off",
      last_status: "failed",
      last_error: "HTTPStatusError: 503",
      consecutive_failures: 3,
      backoff_until: new Date(Date.now() + 5 * HOUR).toISOString(),
    }),
    source({ name: "email", state: "stale", last_success_at: ago(50) }),
    source({ name: "future-source", state: "not_configured", problem: "FUTURE_KEY is not set", last_run_at: null, last_success_at: null }),
  ],
  companies_house: {
    configured: true,
    key_warning: "The key is 9 characters; Companies House REST API keys are 36 (a UUID).",
    matched: 0,
    not_found: 0,
    errors: 12,
    pending: 3,
    last_lookup_at: ago(1),
  },
  llm: {
    configured: true,
    model: "claude-haiku-4-5",
    spent_this_month_usd: 0.5,
    monthly_budget_usd: 2,
    calls_this_month: 120,
    failed_calls_this_month: 1,
  },
  notifications: false,
  scheduler: {
    enabled: true,
    running_here: true,
    running_elsewhere: false,
    times: ["07:30", "18:00"],
    timezone: "Europe/London",
    interval_hours: null,
    next_run: new Date(Date.now() + HOUR).toISOString(),
    last_cycle_at: ago(3),
    last_cycle_outcome: "ok",
    last_cycle_error: null,
  },
  backups: {
    directory: "C:/jobfinder/backups",
    automatic: true,
    interval_hours: 24,
    keep: 14,
    count: 3,
    latest_at: ago(5),
    latest_size_bytes: 2_400_000,
  },
};

describe("Status", () => {
  it("shows each source's health", async () => {
    mockApi({ "GET /system/status": () => STATUS });
    renderRoute(<Status />);

    const reed = await screen.findByRole("article", { name: "Reed" });
    expect(within(reed).getByText("Healthy")).toBeInTheDocument();
    expect(within(reed).getByText("20 runs, 0 failed, 41 new jobs")).toBeInTheDocument();

    const adzuna = screen.getByRole("article", { name: "Adzuna" });
    expect(within(adzuna).getByText("Backing off")).toBeInTheDocument();
    expect(within(adzuna).getByText("HTTPStatusError: 503")).toBeInTheDocument();
    expect(within(adzuna).getByText("Retries after")).toBeInTheDocument();

    const email = screen.getByRole("article", { name: "Alert emails" });
    expect(within(email).getByText("No recent data")).toBeInTheDocument();

    expect(screen.getByRole("article", { name: "future-source" })).toHaveTextContent("FUTURE_KEY is not set");
  });

  it("flags a malformed Companies House key and shows LLM spend and backups", async () => {
    mockApi({ "GET /system/status": () => STATUS });
    renderRoute(<Status />);

    expect(await screen.findByRole("alert")).toHaveTextContent("REST API keys are 36");
    expect(screen.getByText("$0.50 of $2.00 this month")).toBeInTheDocument();
    expect(screen.getByRole("meter", { name: "LLM budget used" })).toHaveAttribute("aria-valuenow", "25");
    expect(screen.getByText("Every 24h, keeping 14")).toBeInTheDocument();
    expect(screen.getByText("2.4 MB")).toBeInTheDocument();
  });

  it("shows the fetch schedule, and when another process owns it", async () => {
    mockApi({ "GET /system/status": () => STATUS });
    const { unmount } = renderRoute(<Status />);
    expect(await screen.findByText("Fetching daily at 07:30 and 18:00")).toBeInTheDocument();
    expect(screen.getByText("Europe/London")).toBeInTheDocument();
    unmount();

    mockApi({
      "GET /system/status": () => ({
        ...STATUS,
        scheduler: { ...STATUS.scheduler, running_here: false, running_elsewhere: true, next_run: null },
      }),
    });
    renderRoute(<Status />);
    expect(await screen.findByText("Scheduled by another process")).toBeInTheDocument();
  });
});
