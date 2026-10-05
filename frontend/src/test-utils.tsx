import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes } from "react-router";
import { vi } from "vitest";

import type { JobDetail, JobSummary, Preferences } from "./api/types";

export interface RecordedRequest {
  method: string;
  path: string;
  params: URLSearchParams;
  body: unknown;
}

/** Returns a JSON body, or a Response for other statuses. */
type Handler = (request: RecordedRequest) => unknown;

/**
 * Stub fetch with handlers keyed by "METHOD /path" (path without the /api prefix).
 * Returns the list of requests made, for assertions.
 */
export function mockApi(handlers: Record<string, Handler>): RecordedRequest[] {
  const requests: RecordedRequest[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: Request) => {
      const url = new URL(input.url);
      const text = await input.text();
      const request: RecordedRequest = {
        method: input.method,
        path: url.pathname.replace(/^\/api/, ""),
        params: url.searchParams,
        body: text ? JSON.parse(text) : undefined,
      };
      requests.push(request);
      const handler = handlers[`${request.method} ${request.path}`];
      if (!handler) return new Response("not mocked", { status: 404 });
      const result = handler(request);
      return result instanceof Response ? result : Response.json(result);
    }),
  );
  return requests;
}

export function renderRoute(ui: ReactElement, { path = "/", route = "/" } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[route]}>
        <Routes>
          <Route path={path} element={ui} />
          <Route path="*" element={<p>other page</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

export const PREFERENCES = {
  must_have_tech: ["Python"],
  nice_to_have_tech: ["AWS"],
  avoid_tech: ["PHP"],
} as unknown as Preferences;

export function makeJob(overrides: Partial<JobSummary> = {}): JobSummary {
  return {
    id: 1,
    title: "Senior Python Developer",
    company_name: "Acme Fintech",
    location: "London",
    region: "London",
    remote_policy: "hybrid",
    contract_type: "permanent",
    seniority: "senior",
    salary: {
      min: 70000,
      max: 80000,
      period: "annual",
      currency: "GBP",
      annual_min: 70000,
      annual_max: 80000,
    },
    tech_stack: ["PHP", "Python", "AWS"],
    score: 82.4,
    filtered_out: false,
    status: "new",
    posted_at: new Date(Date.now() - 2 * 86_400_000).toISOString(),
    first_seen_at: new Date().toISOString(),
    url: "https://reed.example/1",
    sources: ["reed", "adzuna"],
    is_agency: false,
    ...overrides,
  };
}

export function makeJobDetail(overrides: Partial<JobDetail> = {}): JobDetail {
  const description = "Python and AWS. Some PHP.";
  return {
    ...makeJob(),
    application: null,
    company: null,
    extraction: null,
    description,
    description_pasted: false,
    notice: null,
    tech_spans: [
      { tech: "Python", start: 0, end: 6 },
      { tech: "AWS", start: 11, end: 14 },
      { tech: "PHP", start: 21, end: 24 },
    ],
    location_raw: "London (hybrid)",
    ir35: "unknown",
    notes: "",
    last_seen_at: new Date().toISOString(),
    score_breakdown: {
      total: 82.4,
      passed: true,
      excluded_by: [],
      factors: {
        tech: { score: 0.85, weight: 35, points: 29.8, detail: "must-have 1/1 (Python)" },
        salary: { score: 0.8, weight: 25, points: 20, detail: "£75k vs floor £50k" },
      },
    },
    listings: [
      {
        source: "reed",
        url: "https://reed.example/1",
        first_seen_at: new Date().toISOString(),
        last_seen_at: new Date().toISOString(),
      },
      {
        source: "adzuna",
        url: "https://adzuna.example/1",
        first_seen_at: new Date().toISOString(),
        last_seen_at: new Date().toISOString(),
      },
    ],
    ...overrides,
  };
}
