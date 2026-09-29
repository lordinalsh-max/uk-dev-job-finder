import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { Company, JobExtraction } from "../api/types";
import { AtAGlance } from "./AtAGlance";
import { CompanyPanel } from "./CompanyPanel";

function company(overrides: Partial<Company> = {}): Company {
  return {
    name: "Acme Fintech",
    lookup_status: "matched",
    registered_name: "ACME FINTECH LIMITED",
    companies_house_number: "12345678",
    companies_house_url: "https://find-and-update.company-information.service.gov.uk/company/12345678",
    company_status: "active",
    company_type: "ltd",
    incorporated_on: "2019-03-14",
    age_years: 7,
    sic_codes: [{ code: "62012", description: "Business and domestic software development" }],
    registered_address: "1 Example Street, London",
    active_officers: 4,
    is_recruiter: false,
    industry: "Fintech",
    summary: "Builds payment software for small businesses.",
    ...overrides,
  };
}

describe("CompanyPanel", () => {
  it("shows Companies House facts and summary", () => {
    render(<CompanyPanel company={company()} fallbackName="Acme Fintech" />);

    expect(screen.getByText("ACME FINTECH LIMITED")).toBeInTheDocument();
    expect(screen.getByText("Builds payment software for small businesses.")).toBeInTheDocument();
    expect(screen.getByText("2019 (7 yrs)")).toBeInTheDocument();
    expect(screen.getByText("Business and domestic software development")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /View on Companies House/ })).toHaveAttribute(
      "href",
      "https://find-and-update.company-information.service.gov.uk/company/12345678",
    );
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
  });

  it("warns about recruitment agencies and dissolved companies", () => {
    render(
      <CompanyPanel
        company={company({ is_recruiter: true, company_status: "dissolved" })}
        fallbackName="Noir"
      />,
    );

    expect(screen.getByRole("note")).toHaveTextContent("Recruitment agency");
    expect(screen.getByText("Dissolved")).toHaveClass("text-red-700");
  });

  it("explains a missing match and links to search", () => {
    render(
      <CompanyPanel
        company={company({ lookup_status: "not_found", companies_house_url: null, registered_name: null })}
        fallbackName="Ghost Ltd"
      />,
    );

    expect(screen.getByText(/No confident Companies House match/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Search Companies House/ }).getAttribute("href")).toContain(
      "search/companies?q=Acme%20Fintech",
    );
  });

  it("falls back to a search link when there is no company", () => {
    render(<CompanyPanel company={null} fallbackName="Globex" />);
    expect(screen.getByRole("link", { name: /Search Companies House/ }).getAttribute("href")).toContain("q=Globex");
  });
});

describe("AtAGlance", () => {
  it("shows the extracted summary, facts and requirements", () => {
    const extraction: JobExtraction = {
      tech_stack: ["Python"],
      seniority: "senior",
      ir35: "unknown",
      visa_sponsorship: "not_offered",
      years_experience_min: 5,
      remote_policy: "hybrid",
      office_days_per_week: 2,
      key_requirements: ["5+ years Python", "Kubernetes in production"],
      summary: "Builds payment APIs.",
    };
    render(<AtAGlance extraction={extraction} />);

    expect(screen.getByText("Builds payment APIs.")).toBeInTheDocument();
    expect(screen.getByText("5+ years' experience")).toBeInTheDocument();
    expect(screen.getByText("2 office days a week")).toBeInTheDocument();
    expect(screen.getByText("No visa sponsorship")).toBeInTheDocument();
    expect(screen.getByText("Kubernetes in production")).toBeInTheDocument();
  });
});
