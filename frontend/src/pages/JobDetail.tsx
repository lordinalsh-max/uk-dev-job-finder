import type { ReactNode } from "react";
import { Link, useParams } from "react-router";

import type { JobDetail as Job } from "../api/types";
import { AdzunaAttribution } from "../components/AdzunaAttribution";
import { AidsPanel } from "../components/AidsPanel";
import { ApplicationPanel } from "../components/ApplicationPanel";
import { AtAGlance } from "../components/AtAGlance";
import { CompanyPanel } from "../components/CompanyPanel";
import { HighlightedDescription } from "../components/HighlightedDescription";
import { JobTags } from "../components/JobTags";
import { NotesEditor } from "../components/NotesEditor";
import { ScoreBadge } from "../components/ScoreBadge";
import { ScoreBreakdownPanel } from "../components/ScoreBreakdownPanel";
import { StatusActions } from "../components/StatusActions";
import { useJob, useTechPreferences } from "../hooks/useJobs";
import { capitalise, formatAge } from "../lib/format";

const SOURCE_NAMES: Record<string, string> = {
  reed: "Reed",
  adzuna: "Adzuna",
  linkedin: "LinkedIn",
  indeed: "Indeed",
};

function Panel({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
      <h2 className="mb-3 text-sm font-semibold tracking-wide text-slate-500 uppercase dark:text-slate-400">
        {title}
      </h2>
      {children}
    </section>
  );
}

function Postings({ job }: { job: Job }) {
  return (
    <ul className="space-y-2 text-sm">
      {job.listings.map((listing) => (
        <li key={listing.url} className="flex flex-wrap items-center justify-between gap-2">
          <a
            href={listing.url}
            target="_blank"
            rel="noopener noreferrer"
            className="font-medium text-sky-700 hover:underline dark:text-sky-400"
          >
            View on {SOURCE_NAMES[listing.source] ?? capitalise(listing.source)} ↗
          </a>
          <span className="text-xs text-slate-500">
            first seen {formatAge(listing.first_seen_at)}
            {listing.source === "adzuna" && (
              <>
                {" · "}
                <AdzunaAttribution />
              </>
            )}
          </span>
        </li>
      ))}
    </ul>
  );
}

export function JobDetail() {
  const id = Number(useParams().id);
  const { data: job, isPending, isError, error } = useJob(id);
  const { wanted, avoided } = useTechPreferences();

  if (!Number.isInteger(id)) return <p>Invalid job link.</p>;
  if (isPending) return <p className="text-sm text-slate-500">Loading job…</p>;
  if (isError) {
    return (
      <div className="space-y-2">
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          {error.message}
        </p>
        <Link to="/" className="text-sm text-sky-700 hover:underline dark:text-sky-400">
          ← Back to jobs
        </Link>
      </div>
    );
  }

  return (
    <article className="space-y-4">
      <Link to="/" className="text-sm text-sky-700 hover:underline dark:text-sky-400">
        ← Back to jobs
      </Link>

      <header className="flex gap-4">
        <ScoreBadge score={job.score} filteredOut={job.filtered_out} size="lg" />
        <div className="min-w-0 flex-1 space-y-2">
          <h1 className="text-xl font-semibold sm:text-2xl">{job.title}</h1>
          <p className="text-sm text-slate-600 dark:text-slate-400">
            {job.company_name} · posted {formatAge(job.posted_at ?? job.first_seen_at)}
            {job.ir35 !== "unknown" && ` · ${capitalise(job.ir35)} IR35`}
          </p>
          <JobTags job={job} maxTech={20} />
          <StatusActions jobId={job.id} status={job.status} />
        </div>
      </header>

      <div className="grid gap-4 lg:grid-cols-[1fr_20rem]">
        <div className="space-y-4">
          {job.extraction && (
            <Panel title="At a glance">
              <AtAGlance extraction={job.extraction} />
            </Panel>
          )}
          <Panel title="Description">
            {job.description ? (
              <HighlightedDescription
                text={job.description}
                spans={job.tech_spans}
                wanted={wanted}
                avoided={avoided}
              />
            ) : (
              <p className="text-sm text-slate-500">No description. Open the original posting.</p>
            )}
          </Panel>
        </div>
        <aside className="space-y-4">
          <Panel title="Why this score">
            {job.score_breakdown ? (
              <ScoreBreakdownPanel breakdown={job.score_breakdown} />
            ) : (
              <p className="text-sm text-slate-500">Not scored yet.</p>
            )}
          </Panel>
          <Panel title="Application">
            <ApplicationPanel
              key={job.application?.id ?? "none"}
              jobId={job.id}
              application={job.application}
            />
          </Panel>
          <Panel title="Application aids">
            <AidsPanel jobId={job.id} />
          </Panel>
          <Panel title="Original postings">
            <Postings job={job} />
          </Panel>
          <Panel title="Company">
            <CompanyPanel company={job.company} fallbackName={job.company_name} />
          </Panel>
          <Panel title="Your notes">
            <NotesEditor key={job.id} jobId={job.id} notes={job.notes} />
          </Panel>
        </aside>
      </div>
    </article>
  );
}
