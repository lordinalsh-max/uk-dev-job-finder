import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Application, ApplicationAids, TrackerCard } from "../api/types";
import { AidsPanel } from "../components/AidsPanel";
import { ApplicationPanel } from "../components/ApplicationPanel";
import { makeJob, mockApi, renderRoute } from "../test-utils";
import { Tracker } from "./Tracker";

afterEach(() => {
  vi.unstubAllGlobals();
});

function application(overrides: Partial<Application> = {}): Application {
  return {
    id: 1,
    job_id: 1,
    status: "applied",
    created_at: "2026-09-25T09:00:00Z",
    updated_at: "2026-09-26T09:00:00Z",
    applied_at: "2026-09-26T09:00:00Z",
    cv_version: "cv-python-v3",
    next_action: "Chase recruiter",
    next_action_on: "2020-01-01",
    events: [
      { from_status: null, to_status: "shortlisted", at: "2026-09-25T09:00:00Z" },
      { from_status: "shortlisted", to_status: "applied", at: "2026-09-26T09:00:00Z" },
    ],
    ...overrides,
  };
}

function card(id: number, overrides: Partial<Application> = {}): TrackerCard {
  return {
    application: application({ id, job_id: id, ...overrides }),
    job: makeJob({ id, title: `Job ${String(id)}` }),
  };
}

describe("Tracker", () => {
  it("groups applications into stage columns and flags overdue actions", async () => {
    mockApi({
      "GET /applications": () => [
        card(1),
        card(2, { status: "shortlisted", applied_at: null, next_action: null, next_action_on: null }),
        card(3, { status: "interviewing" }),
      ],
    });
    renderRoute(<Tracker />, { path: "/tracker", route: "/tracker" });

    const applied = await screen.findByRole("region", { name: "Applied" });
    expect(within(applied).getByText("Job 1")).toBeInTheDocument();
    expect(within(applied).getByText(/Next: Chase recruiter \(overdue/)).toHaveClass("text-red-700");
    expect(within(screen.getByRole("region", { name: "Shortlisted" })).getByText("Job 2")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Interviewing" })).getByText("Job 3")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Offer" })).getByText("0")).toBeInTheDocument();
  });

  it("moves a card with the stage menu", async () => {
    const requests = mockApi({
      "GET /applications": () => [card(1)],
      "PATCH /applications/1": () => card(1, { status: "interviewing" }),
    });
    renderRoute(<Tracker />, { path: "/tracker", route: "/tracker" });

    fireEvent.change(await screen.findByLabelText("Stage for Job 1"), { target: { value: "interviewing" } });

    await waitFor(() => {
      expect(requests.find((r) => r.method === "PATCH")?.body).toEqual({ status: "interviewing" });
    });
  });

  it("shows an empty state", async () => {
    mockApi({ "GET /applications": () => [] });
    renderRoute(<Tracker />, { path: "/tracker", route: "/tracker" });
    expect(await screen.findByText(/Nothing tracked yet/)).toBeInTheDocument();
  });
});

describe("ApplicationPanel", () => {
  it("adds a job to the tracker", async () => {
    const requests = mockApi({ "POST /applications": () => card(7) });
    renderRoute(<ApplicationPanel jobId={7} application={null} />);

    fireEvent.click(screen.getByRole("button", { name: "Add to tracker" }));

    await waitFor(() => {
      expect(requests.find((r) => r.method === "POST")?.body).toEqual({ job_id: 7 });
    });
  });

  it("saves the next action and shows history", async () => {
    const requests = mockApi({ "PATCH /applications/1": () => card(1) });
    renderRoute(<ApplicationPanel jobId={1} application={application({ next_action: null, next_action_on: null })} />);

    expect(screen.getByText("25/09/2026: Shortlisted")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Next action"), { target: { value: "Prep system design" } });
    fireEvent.change(screen.getByLabelText("Due"), { target: { value: "2026-10-08" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => {
      expect(requests.find((r) => r.method === "PATCH")?.body).toEqual({
        cv_version: "cv-python-v3",
        next_action: "Prep system design",
        next_action_on: "2026-10-08",
      });
    });
  });
});

function aids(overrides: Partial<ApplicationAids> = {}): ApplicationAids {
  return {
    requirements: [
      { text: "5+ years of Python", met: true },
      { text: "AWS experience", met: false },
    ],
    requirements_source: "advert",
    pointers: [{ kind: "gap", text: "Not ticked yet: AWS experience." }],
    plan: null,
    llm_available: false,
    profile_set: false,
    ...overrides,
  };
}

describe("AidsPanel", () => {
  it("ticks requirements and shows pointers", async () => {
    const requests = mockApi({
      "GET /jobs/1/aids": () => aids(),
      "PUT /jobs/1/requirement-checks": () => aids(),
    });
    renderRoute(<AidsPanel jobId={1} />);

    expect(await screen.findByText("Not ticked yet: AWS experience.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "AWS experience" }));

    await waitFor(() => {
      expect(requests.find((r) => r.method === "PUT")?.body).toEqual({
        checks: { "5+ years of Python": true, "AWS experience": true },
      });
    });
    expect(screen.getByText(/Turn on LLM features/)).toBeInTheDocument();
  });

  it("asks for a profile, then generates a tailored plan", async () => {
    const plan = { opening: "I build payment APIs.", points: ["Python: led X"], gaps: [], questions_to_ask: ["How do you deploy?"] };
    mockApi({ "GET /jobs/1/aids": () => aids({ llm_available: true, profile_set: false }) });
    const { unmount } = renderRoute(<AidsPanel jobId={1} />);
    expect(await screen.findByText(/Add a short/)).toBeInTheDocument();
    unmount();

    const requests = mockApi({
      "GET /jobs/1/aids": () => aids({ llm_available: true, profile_set: true }),
      "POST /jobs/1/cover-letter-plan": () => aids({ llm_available: true, profile_set: true, plan }),
    });
    renderRoute(<AidsPanel jobId={1} />);
    fireEvent.click(await screen.findByRole("button", { name: /Generate tailored plan/ }));

    expect(await screen.findByText("I build payment APIs.")).toBeInTheDocument();
    expect(screen.getByText("How do you deploy?")).toBeInTheDocument();
    expect(requests.filter((r) => r.method === "POST")).toHaveLength(1);
  });
});
