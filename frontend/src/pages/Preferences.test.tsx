import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { Preferences as Prefs } from "../api/types";
import { mockApi, renderRoute } from "../test-utils";
import { Preferences } from "./Preferences";

const SAVED: Required<Prefs> = {
  searches: [{ name: "default", keywords: "python developer", location: null, distance_miles: null, min_salary: null, sources: null }],
  locations: [
    { name: "Swindon", latitude: 51.56, longitude: -1.78, max_commute_miles: 20, remote_policies: null },
    { name: "London", latitude: 51.5, longitude: -0.12, max_commute_miles: 10, remote_policies: ["hybrid", "unknown"] },
  ],
  accepted_remote_policies: ["onsite", "hybrid", "remote", "unknown"],
  remote_scores: { remote: 1, hybrid: 0.7, onsite: 0.3, unknown: 0.5 },
  salary_floor: 50000,
  salary_target: null,
  day_rate_floor: null,
  accepted_contract_types: ["permanent", "contract", "temporary", "unknown"],
  must_have_tech: ["Python"],
  nice_to_have_tech: ["AWS"],
  avoid_tech: [],
  seniority_min: null,
  seniority_max: null,
  excluded_companies: [],
  excluded_title_keywords: [],
  excluded_phrases: [],
  profile: "Six years of Python.",
  recency_half_life_days: 7,
  unknown_salary_score: 0.5,
  unknown_location_score: 0.5,
  weights: { tech: 35, salary: 25, commute: 15, recency: 10, remote: 15 },
};

function api(overrides: Record<string, (r: { body: unknown }) => unknown> = {}) {
  return mockApi({
    "GET /preferences": () => SAVED,
    "GET /preferences/tech": () => ({ names: ["AWS", "Go", "Python"] }),
    "POST /preferences/preview": ({ body }) => ({
      total: 10,
      passed: (body as Prefs).salary_floor === 50000 ? 4 : 6,
      currently_passing: 4,
      unknown_tech: [...((body as Prefs).must_have_tech ?? [])].filter((t) => t === "Cobol"),
    }),
    "PUT /preferences": () => ({ scored: 10, passed: 6, unknown_tech: [] }),
    ...overrides,
  });
}

const render = () => renderRoute(<Preferences />, { path: "/preferences", route: "/preferences" });

describe("Preferences", () => {
  it("edits the profile and saves everything", async () => {
    const requests = api();
    render();

    const profile = await screen.findByLabelText("Profile");
    expect(profile).toHaveValue("Six years of Python.");
    expect(await screen.findByText("4")).toBeInTheDocument(); // "4 of 10 jobs pass"
    expect(screen.getByRole("button", { name: "Save and rescore" })).toBeDisabled();

    fireEvent.change(profile, { target: { value: "Seven years of Python and AWS." } });
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
    expect(screen.getByText("30 / 8,000")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Salary floor (£/year)"), { target: { value: "60000" } });
    expect(await screen.findByText(/\+2 vs saved/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Save and rescore" }));
    expect(await screen.findByText(/Saved\. 6 of 10 jobs pass/)).toBeInTheDocument();

    const put = requests.find((r) => r.method === "PUT");
    expect(put?.body).toMatchObject({ profile: "Seven years of Python and AWS.", salary_floor: 60000 });
  });

  it("adds and removes tech and flags names the scorer doesn't know", async () => {
    api();
    render();
    const mustHave = await screen.findByLabelText("Must have");

    fireEvent.change(mustHave, { target: { value: "Cobol" } });
    fireEvent.keyDown(mustHave, { key: "Enter" });
    const chip = await screen.findByTitle(/Not in the keyword dictionary/);
    expect(chip).toHaveTextContent("Cobol");

    fireEvent.click(screen.getByRole("button", { name: "Remove Python" }));
    expect(screen.queryByRole("button", { name: "Remove Python" })).not.toBeInTheDocument();
  });

  it("clears coordinates when a location is renamed, so it is looked up again", async () => {
    const requests = api();
    render();
    const places = await screen.findAllByLabelText("Place");
    expect(screen.getAllByText("Located")).toHaveLength(2);

    fireEvent.change(places[0] as HTMLElement, { target: { value: "Marlborough" } });
    expect(screen.getAllByText("Located")).toHaveLength(1);

    fireEvent.click(screen.getByRole("button", { name: "Save and rescore" }));
    await waitFor(() => {
      expect(requests.some((r) => r.method === "PUT")).toBe(true);
    });
    const body = requests.find((r) => r.method === "PUT")?.body as Prefs;
    expect(body.locations?.[0]).toMatchObject({ name: "Marlborough", latitude: null, longitude: null });
  });

  it("imports a preferences file through validation", async () => {
    const requests = api({
      "POST /preferences/validate": () => ({ ...SAVED, profile: "Imported profile", must_have_tech: ["Go"] }),
    });
    render();
    await screen.findByLabelText("Profile");

    const file = new File([JSON.stringify({ profile: "Imported profile", must_have_tech: ["golang"] })], "preferences.json", {
      type: "application/json",
    });
    fireEvent.change(screen.getByLabelText("Import preferences file"), { target: { files: [file] } });

    expect(await screen.findByText(/Loaded preferences.json/)).toBeInTheDocument();
    expect(screen.getByLabelText("Profile")).toHaveValue("Imported profile");
    expect(screen.getByRole("button", { name: "Remove Go" })).toBeInTheDocument();
    expect(requests.find((r) => r.path === "/preferences/validate")?.body).toEqual({
      profile: "Imported profile",
      must_have_tech: ["golang"],
    });
    expect(requests.some((r) => r.method === "PUT")).toBe(false); // not saved yet
  });

  it("rejects a file that isn't JSON", async () => {
    api();
    render();
    await screen.findByLabelText("Profile");
    const file = new File(["not json"], "notes.txt");
    fireEvent.change(screen.getByLabelText("Import preferences file"), { target: { files: [file] } });
    expect(await screen.findByText("notes.txt isn't valid JSON.")).toBeInTheDocument();
  });

  it("shows why a save was rejected", async () => {
    api({
      "PUT /preferences": () => Response.json({ detail: "could not find location 'Atlantis'" }, { status: 422 }),
    });
    render();
    fireEvent.change(await screen.findByLabelText("Profile"), { target: { value: "x" } });
    fireEvent.click(screen.getByRole("button", { name: "Save and rescore" }));

    const alert = await screen.findByText(/Not saved/);
    expect(alert).toHaveTextContent("could not find location 'Atlantis'");
    expect(within(alert).queryByText(/HTTP/)).not.toBeInTheDocument();
  });
});
