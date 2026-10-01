import { useState } from "react";
import { Link } from "react-router";

import type { ApplicationStatus, TrackerCard } from "../api/types";
import { ScoreBadge } from "../components/ScoreBadge";
import { useApplications, useUpdateApplication } from "../hooks/useApplications";
import { formatAge } from "../lib/format";
import { STAGES } from "../lib/stages";

function isOverdue(date: string | null | undefined, today = new Date()): boolean {
  if (!date) return false;
  return new Date(`${date}T23:59:59`) < today;
}

function Card({ card, onMove }: { card: TrackerCard; onMove: (status: ApplicationStatus) => void }) {
  const { application: app, job } = card;
  const overdue = isOverdue(app.next_action_on);
  return (
    <article
      draggable
      onDragStart={(event) => {
        event.dataTransfer.setData("text/plain", String(app.id));
        event.dataTransfer.effectAllowed = "move";
      }}
      className="cursor-grab space-y-2 rounded-lg border border-slate-200 bg-white p-3 text-sm shadow-sm active:cursor-grabbing dark:border-slate-800 dark:bg-slate-900"
    >
      <div className="flex items-start gap-2">
        <ScoreBadge score={job.score} filteredOut={job.filtered_out} />
        <div className="min-w-0">
          <Link to={`/jobs/${String(job.id)}`} className="font-medium hover:underline">
            {job.title}
          </Link>
          <p className="truncate text-slate-600 dark:text-slate-400">{job.company_name}</p>
        </div>
      </div>
      <p className="text-xs text-slate-500">
        {app.applied_at ? `Applied ${formatAge(app.applied_at)}` : `Added ${formatAge(app.created_at)}`}
        {app.cv_version && ` · CV: ${app.cv_version}`}
      </p>
      {app.next_action && (
        <p className={`text-xs ${overdue ? "font-medium text-red-700 dark:text-red-400" : "text-slate-600 dark:text-slate-400"}`}>
          Next: {app.next_action}
          {app.next_action_on && ` (${overdue ? "overdue, " : ""}${app.next_action_on})`}
        </p>
      )}
      <label className="block text-xs">
        <span className="sr-only">Stage for {job.title}</span>
        <select
          value={app.status}
          onChange={(event) => {
            onMove(event.target.value as ApplicationStatus);
          }}
          className="w-full rounded border border-slate-300 bg-white px-1.5 py-1 dark:border-slate-700 dark:bg-slate-900"
        >
          {STAGES.map((stage) => (
            <option key={stage.status} value={stage.status}>
              {stage.label}
            </option>
          ))}
        </select>
      </label>
    </article>
  );
}

export function Tracker() {
  const { data, isPending, isError, error } = useApplications();
  const update = useUpdateApplication();
  const [dragOver, setDragOver] = useState<ApplicationStatus | null>(null);

  const move = (id: number, status: ApplicationStatus) => {
    update.mutate({ id, update: { status } });
  };

  if (isPending) return <p className="text-sm text-slate-500">Loading tracker…</p>;
  if (isError) return <p role="alert" className="text-sm text-red-700">{error.message}</p>;

  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h1 className="text-xl font-semibold">Applications</h1>
        <p className="text-sm text-slate-600 dark:text-slate-400">
          Shortlist jobs on the dashboard to add them. Drag cards or use the stage menu.
        </p>
      </div>
      {update.isError && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-400">{update.error.message}</p>
      )}
      {data.length === 0 ? (
        <p className="rounded-lg border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500 dark:border-slate-700">
          Nothing tracked yet. Shortlist a job from the <Link to="/" className="underline">dashboard</Link>.
        </p>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
          {STAGES.map((stage) => {
            const cards = data.filter((card) => card.application.status === stage.status);
            return (
              <div
                key={stage.status}
                role="region"
                aria-label={stage.label}
                onDragOver={(event) => {
                  event.preventDefault();
                  setDragOver(stage.status);
                }}
                onDragLeave={() => {
                  setDragOver(null);
                }}
                onDrop={(event) => {
                  event.preventDefault();
                  setDragOver(null);
                  const id = Number(event.dataTransfer.getData("text/plain"));
                  if (id) move(id, stage.status);
                }}
                className={`${dragOver === stage.status ? "bg-sky-50 dark:bg-sky-950" : "bg-slate-100 dark:bg-slate-900/50"} min-h-32 space-y-2 rounded-lg p-2`}
              >
                <h2 className="flex justify-between px-1 text-sm font-semibold">
                  {stage.label}
                  <span className="text-slate-500">{cards.length}</span>
                </h2>
                {cards.map((card) => (
                  <Card
                    key={card.application.id}
                    card={card}
                    onMove={(status) => {
                      move(card.application.id, status);
                    }}
                  />
                ))}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
