import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { JobPage } from "../api/types";
import { PREFERENCES, makeJob, mockApi, renderRoute } from "../test-utils";
import { Dashboard } from "./Dashboard";

function page(items = [makeJob(), makeJob({ id: 2, title: "Go Engineer", score: 55, sources: ["reed"], first_seen_at: "2020-01-01T00:00:00Z" })]): JobPage {
  return { items, total: items.length, limit: 25, offset: 0 };
}

beforeEach(() => {
  localStorage.setItem("jobfinder:lastVisit", new Date(Date.now() - 86_400_000).toISOString());
});

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe("Dashboard", () => {
  it("lists jobs with score, tags, new marker and attribution", async () => {
    mockApi({ "GET /jobs": () => page(), "GET /preferences": () => PREFERENCES });
    renderRoute(<Dashboard />);

    const card = (await screen.findByRole("link", { name: "Senior Python Developer" })).closest("article");
    expect(card).not.toBeNull();
    const first = within(card as HTMLElement);
    expect(first.getByText("82")).toBeInTheDocument();
    expect(first.getByText("£70k–£80k")).toBeInTheDocument();
    expect(first.getByText("Hybrid")).toBeInTheDocument();
    expect(first.getByText("New")).toBeInTheDocument();
    expect(first.getByText("Adzuna")).toBeInTheDocument();
    expect(first.getByText(/on 2 boards/)).toBeInTheDocument();
    // Preferred tech is sorted first and highlighted.
    const chips = first.getAllByText(/^(Python|AWS|PHP)$/).map((el) => el.textContent);
    await waitFor(() => {
      expect(first.getByText("Python").className).toContain("emerald");
    });
    expect(chips).toContain("PHP");

    const second = within(
      screen.getByRole("link", { name: "Go Engineer" }).closest("article") as HTMLElement,
    );
    expect(second.queryByText("New")).not.toBeInTheDocument();
    expect(second.queryByText("Adzuna")).not.toBeInTheDocument();
    expect(screen.getByText(/2 jobs · 1 new since your last visit/)).toBeInTheDocument();
  });

  it("requests new and shortlisted jobs by best match by default", async () => {
    const requests = mockApi({ "GET /jobs": () => page(), "GET /preferences": () => PREFERENCES });
    renderRoute(<Dashboard />);
    await screen.findByText("Go Engineer");

    const params = requests.find((r) => r.path === "/jobs")?.params;
    expect(params?.getAll("status")).toEqual(["new", "shortlisted"]);
    expect(params?.get("sort")).toBe("score");
    expect(params?.get("include_filtered")).toBeNull();
  });

  it("sends filters from the filter bar", async () => {
    const requests = mockApi({ "GET /jobs": () => page(), "GET /preferences": () => PREFERENCES });
    renderRoute(<Dashboard />);
    await screen.findByText("Go Engineer");

    fireEvent.click(screen.getByRole("button", { name: "Remote" }));
    fireEvent.change(screen.getByLabelText("Minimum score"), { target: { value: "70" } });
    fireEvent.change(screen.getByLabelText("Search jobs"), { target: { value: "django" } });

    await waitFor(() => {
      const last = requests.filter((r) => r.path === "/jobs").at(-1)?.params;
      expect(last?.get("q")).toBe("django");
      expect(last?.getAll("remote")).toEqual(["remote"]);
      expect(last?.get("min_score")).toBe("70");
    });
  });

  it("updates a job's status", async () => {
    const requests = mockApi({
      "GET /jobs": () => page(),
      "GET /preferences": () => PREFERENCES,
      "PATCH /jobs/1": () => ({ ...makeJob(), status: "shortlisted" }),
    });
    renderRoute(<Dashboard />);
    const card = (await screen.findByRole("link", { name: "Senior Python Developer" })).closest("article");

    fireEvent.click(within(card as HTMLElement).getByRole("button", { name: "Shortlist" }));

    await waitFor(() => {
      expect(requests.find((r) => r.method === "PATCH")?.body).toEqual({ status: "shortlisted" });
    });
  });

  it("shows an empty state", async () => {
    mockApi({ "GET /jobs": () => page([]), "GET /preferences": () => PREFERENCES });
    renderRoute(<Dashboard />);
    expect(await screen.findByText(/No jobs match/)).toBeInTheDocument();
  });
});
