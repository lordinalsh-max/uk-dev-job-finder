import type { JobExtraction } from "../api/types";

const VISA: Record<JobExtraction["visa_sponsorship"], string | null> = {
  offered: "Visa sponsorship offered",
  not_offered: "No visa sponsorship",
  unknown: null,
};

/** LLM-extracted summary and requirements (shown only when LLM enrichment is on). */
export function AtAGlance({ extraction }: { extraction: JobExtraction }) {
  const facts = [
    extraction.years_experience_min != null ? `${String(extraction.years_experience_min)}+ years' experience` : null,
    extraction.office_days_per_week != null
      ? `${String(extraction.office_days_per_week)} office day${extraction.office_days_per_week === 1 ? "" : "s"} a week`
      : null,
    VISA[extraction.visa_sponsorship],
  ].filter((fact): fact is string => fact != null);

  return (
    <div className="space-y-3 text-sm">
      <p>{extraction.summary}</p>
      {facts.length > 0 && (
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-slate-600 dark:text-slate-400">
          {facts.map((fact) => (
            <li key={fact}>{fact}</li>
          ))}
        </ul>
      )}
      {extraction.key_requirements.length > 0 && (
        <div>
          <p className="font-medium">Key requirements</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-5">
            {extraction.key_requirements.map((requirement) => (
              <li key={requirement}>{requirement}</li>
            ))}
          </ul>
        </div>
      )}
      <p className="text-xs text-slate-500">Extracted by AI from the advert. Check the original.</p>
    </div>
  );
}
