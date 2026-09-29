import type { Company } from "../api/types";
import { capitalise } from "../lib/format";

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-3">
      <dt className="text-slate-500 dark:text-slate-400">{label}</dt>
      <dd className="text-right">{children}</dd>
    </div>
  );
}

function searchUrl(name: string): string {
  return `https://find-and-update.company-information.service.gov.uk/search/companies?q=${encodeURIComponent(name)}`;
}

export function CompanyPanel({ company, fallbackName }: { company: Company | null; fallbackName: string }) {
  if (!company) {
    return (
      <p className="text-sm">
        {fallbackName}.{" "}
        <a href={searchUrl(fallbackName)} target="_blank" rel="noopener noreferrer" className="text-sky-700 hover:underline dark:text-sky-400">
          Search Companies House ↗
        </a>
      </p>
    );
  }

  const status = company.company_status;
  return (
    <div className="space-y-3 text-sm">
      <div>
        <p className="font-medium">{company.registered_name ?? company.name}</p>
        {company.industry && <p className="text-slate-600 dark:text-slate-400">{company.industry}</p>}
      </div>

      {company.is_recruiter && (
        <p role="note" className="rounded-md bg-amber-50 p-2 text-amber-900 dark:bg-amber-950 dark:text-amber-200">
          Recruitment agency: the actual employer probably isn't named. Ask the recruiter who the client is before applying elsewhere.
        </p>
      )}

      {company.summary && <p>{company.summary}</p>}

      {company.lookup_status === "matched" ? (
        <dl className="space-y-1">
          {status && (
            <Fact label="Status">
              <span className={status === "active" ? "" : "font-medium text-red-700 dark:text-red-400"}>
                {capitalise(status.replace(/-/g, " "))}
              </span>
            </Fact>
          )}
          {company.incorporated_on && (
            <Fact label="Incorporated">
              {new Date(company.incorporated_on).getFullYear()}
              {company.age_years != null && ` (${String(company.age_years)} yr${company.age_years === 1 ? "" : "s"})`}
            </Fact>
          )}
          {company.company_type && <Fact label="Type">{company.company_type.toUpperCase()}</Fact>}
          {company.active_officers != null && <Fact label="Active officers">{company.active_officers}</Fact>}
          {company.registered_address && <Fact label="Registered">{company.registered_address}</Fact>}
          {company.sic_codes.length > 0 && (
            <Fact label="Activity">
              <ul>
                {company.sic_codes.map((sic) => (
                  <li key={sic.code} title={`SIC ${sic.code}`}>
                    {sic.description ?? `SIC ${sic.code}`}
                  </li>
                ))}
              </ul>
            </Fact>
          )}
        </dl>
      ) : (
        <p className="text-slate-600 dark:text-slate-400">
          {company.lookup_status === "not_found"
            ? "No confident Companies House match for this name."
            : company.lookup_status === "error"
              ? "Companies House lookup failed; it'll retry on the next fetch."
              : "Not looked up yet (needs COMPANIES_HOUSE_API_KEY)."}
        </p>
      )}

      <a
        href={company.companies_house_url ?? searchUrl(company.name)}
        target="_blank"
        rel="noopener noreferrer"
        className="inline-block text-sky-700 hover:underline dark:text-sky-400"
      >
        {company.companies_house_url ? "View on Companies House ↗" : "Search Companies House ↗"}
      </a>
    </div>
  );
}
