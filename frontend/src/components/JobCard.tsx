import { Link } from "react-router";

import type { JobSummary } from "../api/types";
import { formatAge } from "../lib/format";
import { AdzunaAttribution } from "./AdzunaAttribution";
import { JobTags } from "./JobTags";
import { ScoreBadge } from "./ScoreBadge";
import { StatusActions } from "./StatusActions";

export function JobCard({ job, isNew }: { job: JobSummary; isNew: boolean }) {
  const posted = job.posted_at ?? job.first_seen_at;

  return (
    <article
      className={`${job.status === "dismissed" ? "opacity-60" : ""} flex gap-3 rounded-lg border border-slate-200 bg-white p-4 sm:gap-4 dark:border-slate-800 dark:bg-slate-900`}
    >
      <ScoreBadge score={job.score} filteredOut={job.filtered_out} />
      <div className="min-w-0 flex-1 space-y-2">
        <div>
          <div className="flex flex-wrap items-baseline gap-x-2">
            <h2 className="text-base font-semibold">
              <Link to={`/jobs/${String(job.id)}`} className="hover:underline">
                {job.title}
              </Link>
            </h2>
            {isNew && (
              <span className="rounded bg-sky-600 px-1.5 py-0.5 text-[10px] font-bold tracking-wide text-white uppercase">
                New
              </span>
            )}
          </div>
          <p className="text-sm text-slate-600 dark:text-slate-400">
            {job.company_name} · {formatAge(posted)}
            {job.sources.length > 1 && ` · on ${String(job.sources.length)} boards`}
          </p>
        </div>
        <JobTags job={job} />
        <div className="flex flex-wrap items-center justify-between gap-2">
          <StatusActions jobId={job.id} status={job.status} />
          {job.sources.includes("adzuna") && <AdzunaAttribution />}
        </div>
      </div>
    </article>
  );
}
