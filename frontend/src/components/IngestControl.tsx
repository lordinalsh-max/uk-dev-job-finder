import { useIngestRuns, useStartIngest } from "../hooks/useIngest";
import { formatAge } from "../lib/format";

function formatIn(iso: string, now = new Date()): string {
  const minutes = Math.round((new Date(iso).getTime() - now.getTime()) / 60_000);
  if (minutes <= 1) return "in a minute";
  if (minutes < 60) return `in ${String(minutes)} min`;
  return `in ${String(Math.round(minutes / 60))}h`;
}

/** Last fetch, next scheduled fetch, and a "Fetch now" button. */
export function IngestControl() {
  const { data } = useIngestRuns();
  const start = useStartIngest();

  const running = (data?.running ?? false) || start.isPending;
  const last = data?.runs.find((run) => run.status !== "running");
  const lastFailed = !running && last?.status === "failed";

  let status: string;
  if (running) status = "Fetching jobs…";
  else if (!last) status = "Never fetched";
  else status = `Fetched ${formatAge(last.started_at)}${lastFailed ? " (failed)" : ""}`;
  if (!running && data?.next_scheduled_run) status += ` · next ${formatIn(data.next_scheduled_run)}`;

  return (
    <div className="flex items-center gap-2 text-sm">
      <span
        className={lastFailed ? "text-red-600 dark:text-red-400" : "text-slate-600 dark:text-slate-400"}
        title={lastFailed ? `Last fetch failed: ${last.error_message ?? "unknown error"}` : undefined}
        aria-live="polite"
      >
        {status}
      </span>
      <button
        type="button"
        disabled={running}
        onClick={() => {
          start.mutate();
        }}
        className="rounded-md border border-slate-300 px-2.5 py-1 font-medium hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:hover:bg-slate-800"
      >
        Fetch now
      </button>
      {start.isError && (
        <span role="alert" className="text-xs text-red-600 dark:text-red-400">
          {start.error.message}
        </span>
      )}
    </div>
  );
}
