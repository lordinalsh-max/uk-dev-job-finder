import { fireEvent, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { JobDetail as Job } from "../api/types";
import { JobDetail } from "../pages/JobDetail";
import { PREFERENCES, makeJobDetail, mockApi, renderRoute } from "../test-utils";

afterEach(() => {
  vi.unstubAllGlobals();
});

const SNIPPET = "London (Hybrid) - Actively recruiting";
const ADVERT = "Requirements:\n- 5+ years of Python\n- Kubernetes";

function linkedinJob(overrides: Partial<Job> = {}): Job {
  return makeJobDetail({
    sources: ["linkedin"],
    url: "https://www.linkedin.com/jobs/view/1/",
    description: SNIPPET,
    tech_spans: [],
    listings: [],
    ...overrides,
  });
}

function renderDetail() {
  return renderRoute(<JobDetail />, { path: "/jobs/:id", route: "/jobs/1" });
}

describe("AdvertEditor", () => {
  it("asks for the full advert on an alert-email job and saves it", async () => {
    const requests = mockApi({
      "GET /jobs/1": () => linkedinJob(),
      "GET /preferences": () => PREFERENCES,
      "PUT /jobs/1/advert": () => linkedinJob({ description: ADVERT, description_pasted: true }),
    });
    renderDetail();

    expect(await screen.findByText(/came from a LinkedIn alert email/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the posting" })).toHaveAttribute(
      "href",
      "https://www.linkedin.com/jobs/view/1/",
    );
    expect(screen.getByText(`Snippet from the alert: ${SNIPPET}`)).toBeInTheDocument();
    const save = screen.getByRole("button", { name: "Save advert" });
    expect(save).toBeDisabled();

    fireEvent.change(screen.getByLabelText("Advert text"), { target: { value: ADVERT } });
    fireEvent.click(save);

    expect(await screen.findByText("Pasted by you")).toBeInTheDocument();
    expect(screen.getByText(/5\+ years of Python/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Advert text")).not.toBeInTheDocument();
    expect(requests.find((r) => r.method === "PUT")?.body).toEqual({ text: ADVERT });
    // The aids are refetched with the new text.
    expect(requests.filter((r) => r.path === "/jobs/1/aids").length).toBeGreaterThan(0);
  });

  it("reverts a pasted advert after confirming", async () => {
    const requests = mockApi({
      "GET /jobs/1": () => linkedinJob({ description: ADVERT, description_pasted: true }),
      "GET /preferences": () => PREFERENCES,
      "DELETE /jobs/1/advert": () => linkedinJob(),
    });
    renderDetail();

    fireEvent.click(await screen.findByRole("button", { name: "Revert to original" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, revert" }));

    expect(await screen.findByText(/came from a LinkedIn alert email/)).toBeInTheDocument();
    expect(requests.some((r) => r.method === "DELETE" && r.path === "/jobs/1/advert")).toBe(true);
  });

  it("lets you edit any job's advert and shows notices", async () => {
    mockApi({
      "GET /jobs/1": () => makeJobDetail(),
      "GET /preferences": () => PREFERENCES,
      "PUT /jobs/1/advert": () =>
        makeJobDetail({
          description: "Edited",
          description_pasted: true,
          notice: "Saved, but LLM extraction didn't run: monthly budget of $2.00 reached.",
        }),
    });
    renderDetail();

    // A Reed job has its full text, so there's no prompt, just an edit button.
    expect(screen.queryByText(/alert email/)).not.toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: "Edit advert text" }));
    const box = screen.getByLabelText("Advert text");
    expect(box).toHaveValue("Python and AWS. Some PHP.");

    fireEvent.change(box, { target: { value: "Edited" } });
    fireEvent.click(screen.getByRole("button", { name: "Save advert" }));

    expect(await screen.findByRole("status")).toHaveTextContent("monthly budget of $2.00 reached");
  });

  it("shows why a save failed", async () => {
    mockApi({
      "GET /jobs/1": () => linkedinJob(),
      "GET /preferences": () => PREFERENCES,
      "PUT /jobs/1/advert": () => Response.json({ detail: "The pasted text is empty" }, { status: 422 }),
    });
    renderDetail();

    fireEvent.change(await screen.findByLabelText("Advert text"), { target: { value: "  " } });
    expect(screen.getByRole("button", { name: "Save advert" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Advert text"), { target: { value: "x" } });
    fireEvent.click(screen.getByRole("button", { name: "Save advert" }));

    expect(await screen.findByText("Not saved: The pasted text is empty")).toHaveAttribute("role", "alert");
  });
});
