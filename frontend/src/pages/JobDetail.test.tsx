import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PREFERENCES, makeJobDetail, mockApi, renderRoute } from "../test-utils";
import { JobDetail } from "./JobDetail";

afterEach(() => {
  vi.unstubAllGlobals();
});

function renderDetail() {
  return renderRoute(<JobDetail />, { path: "/jobs/:id", route: "/jobs/1" });
}

describe("JobDetail", () => {
  it("shows the job, highlighted tech, score breakdown and postings", async () => {
    mockApi({ "GET /jobs/1": () => makeJobDetail(), "GET /preferences": () => PREFERENCES });
    renderDetail();

    expect(await screen.findByRole("heading", { name: "Senior Python Developer" })).toBeInTheDocument();

    await waitFor(() => {
      const marks = document.querySelectorAll("mark");
      expect([...marks].map((m) => [m.textContent, m.className.includes("emerald") ? "wanted" : m.className.includes("red") ? "avoided" : "other"])).toEqual([
        ["Python", "wanted"],
        ["AWS", "wanted"],
        ["PHP", "avoided"],
      ]);
    });

    expect(screen.getByText("must-have 1/1 (Python)")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /View on Reed/ })).toHaveAttribute("href", "https://reed.example/1");
    expect(screen.getByRole("link", { name: /View on Adzuna/ })).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByRole("link", { name: /Jobs by/ })).toHaveAttribute("href", "https://www.adzuna.co.uk");
  });

  it("explains why a job was excluded", async () => {
    mockApi({
      "GET /jobs/1": () =>
        makeJobDetail({
          filtered_out: true,
          score_breakdown: {
            total: 40,
            passed: false,
            excluded_by: ["onsite roles not accepted"],
            factors: {},
          },
        }),
      "GET /preferences": () => PREFERENCES,
    });
    renderDetail();

    expect(await screen.findByText("onsite roles not accepted")).toBeInTheDocument();
  });

  it("saves notes", async () => {
    const requests = mockApi({
      "GET /jobs/1": () => makeJobDetail(),
      "GET /preferences": () => PREFERENCES,
      "PATCH /jobs/1": (request) => makeJobDetail(request.body as object),
    });
    renderDetail();

    const notes = await screen.findByLabelText("Notes");
    fireEvent.change(notes, { target: { value: "Ask about on-call" } });
    fireEvent.click(screen.getByRole("button", { name: "Save notes" }));

    await waitFor(() => {
      expect(requests.find((r) => r.method === "PATCH")?.body).toEqual({ notes: "Ask about on-call" });
    });
  });

  it("shows an error for a missing job", async () => {
    mockApi({ "GET /preferences": () => PREFERENCES });
    renderDetail();
    expect(await screen.findByRole("alert")).toHaveTextContent("HTTP 404");
  });
});
