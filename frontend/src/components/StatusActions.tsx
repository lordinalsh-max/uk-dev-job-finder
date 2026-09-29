import type { JobStatus } from "../api/types";
import { useUpdateJob } from "../hooks/useJobs";

const ACTIONS: { status: JobStatus; label: string; active: string }[] = [
  { status: "shortlisted", label: "Shortlist", active: "bg-amber-500 text-slate-950 border-amber-500" },
  { status: "applied", label: "Applied", active: "bg-emerald-600 text-white border-emerald-600" },
  { status: "dismissed", label: "Dismiss", active: "bg-slate-600 text-white border-slate-600" },
];

/** Toggle buttons: clicking the active status puts the job back to "new". */
export function StatusActions({ jobId, status }: { jobId: number; status: JobStatus }) {
  const update = useUpdateJob(jobId);

  return (
    <div className="flex flex-wrap gap-1.5" role="group" aria-label="Job status">
      {ACTIONS.map((action) => {
        const active = status === action.status;
        return (
          <button
            key={action.status}
            type="button"
            aria-pressed={active}
            disabled={update.isPending}
            onClick={() => {
              update.mutate({ status: active ? "new" : action.status });
            }}
            className={`${active ? action.active : "border-slate-300 hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"} rounded-md border px-2.5 py-1 text-xs font-medium transition-colors disabled:opacity-60`}
          >
            {action.label}
          </button>
        );
      })}
      {update.isError && (
        <span role="alert" className="text-xs text-red-600 dark:text-red-400">
          Couldn't save. Try again.
        </span>
      )}
    </div>
  );
}
