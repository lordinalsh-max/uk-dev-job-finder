import { Link } from "react-router";

import { useAids, useGeneratePlan, useSetRequirementChecks } from "../hooks/useApplications";

const KIND_LABEL = { strength: "Lead with", gap: "Address", company: "Show you know them", practical: "Practical" } as const;

export function AidsPanel({ jobId }: { jobId: number }) {
  const { data: aids, isPending, isError, error } = useAids(jobId);
  const setChecks = useSetRequirementChecks(jobId);
  const generate = useGeneratePlan(jobId);

  if (isPending) return <p className="text-sm text-slate-500">Loading…</p>;
  if (isError) return <p role="alert" className="text-sm text-red-700">{error.message}</p>;

  const toggle = (text: string, met: boolean) => {
    const checks = Object.fromEntries(aids.requirements.map((r) => [r.text, r.met]));
    setChecks.mutate({ ...checks, [text]: met });
  };

  return (
    <div className="space-y-4 text-sm">
      <div>
        <p className="font-medium">Requirements checklist</p>
        {aids.requirements.length === 0 ? (
          <p className="text-slate-600 dark:text-slate-400">
            No requirements list found in this advert{aids.llm_available ? "" : " (LLM extraction is off)"}.
          </p>
        ) : (
          <ul className="mt-1 space-y-1">
            {aids.requirements.map((req) => (
              <li key={req.text}>
                <label className="flex items-start gap-2">
                  <input
                    type="checkbox"
                    checked={req.met}
                    onChange={(event) => {
                      toggle(req.text, event.target.checked);
                    }}
                    className="mt-0.5"
                  />
                  <span>{req.text}</span>
                </label>
              </li>
            ))}
          </ul>
        )}
        {aids.requirements.length > 0 && (
          <p className="mt-1 text-xs text-slate-500">
            {aids.requirements_source === "llm" ? "Extracted by AI from the advert." : "From the advert's requirements section."}{" "}
            Tick what you can evidence.
          </p>
        )}
      </div>

      {aids.pointers.length > 0 && (
        <div>
          <p className="font-medium">Cover letter pointers</p>
          <ul className="mt-1 space-y-1.5">
            {aids.pointers.map((pointer) => (
              <li key={pointer.text}>
                <span className="text-xs font-semibold tracking-wide text-slate-500 uppercase">{KIND_LABEL[pointer.kind]}</span>
                <p>{pointer.text}</p>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="space-y-2 border-t border-slate-200 pt-3 dark:border-slate-800">
        <p className="font-medium">Tailored plan (AI)</p>
        {aids.plan ? (
          <div className="space-y-2">
            <p className="italic">{aids.plan.opening}</p>
            <ul className="list-disc space-y-1 pl-5">
              {aids.plan.points.map((point) => <li key={point}>{point}</li>)}
            </ul>
            {aids.plan.gaps.length > 0 && (
              <>
                <p className="text-xs font-semibold tracking-wide text-slate-500 uppercase">Gaps to address</p>
                <ul className="list-disc space-y-1 pl-5">{aids.plan.gaps.map((gap) => <li key={gap}>{gap}</li>)}</ul>
              </>
            )}
            {aids.plan.questions_to_ask.length > 0 && (
              <>
                <p className="text-xs font-semibold tracking-wide text-slate-500 uppercase">Questions to ask</p>
                <ul className="list-disc space-y-1 pl-5">{aids.plan.questions_to_ask.map((q) => <li key={q}>{q}</li>)}</ul>
              </>
            )}
          </div>
        ) : !aids.llm_available ? (
          <p className="text-slate-600 dark:text-slate-400">Turn on LLM features (ENABLE_LLM) to generate one.</p>
        ) : !aids.profile_set ? (
          <p className="text-slate-600 dark:text-slate-400">
            Add a short profile (your background) on the{" "}
            <Link to="/preferences#profile" className="text-sky-700 hover:underline dark:text-sky-400">
              Preferences page
            </Link>{" "}
            so the plan can use your experience.
          </p>
        ) : (
          <button
            type="button"
            disabled={generate.isPending}
            onClick={() => {
              generate.mutate();
            }}
            className="rounded-md border border-slate-300 px-3 py-1.5 font-medium hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:hover:bg-slate-800"
          >
            {generate.isPending ? "Generating…" : "Generate tailored plan (1 AI call)"}
          </button>
        )}
        {generate.isError && <p role="alert" className="text-xs text-red-600">{generate.error.message}</p>}
      </div>
    </div>
  );
}
