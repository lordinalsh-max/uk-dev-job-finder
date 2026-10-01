import { useState } from "react";

import type { Application, ApplicationStatus } from "../api/types";
import { useStartApplication, useUpdateApplication } from "../hooks/useApplications";
import { capitalise } from "../lib/format";
import { STAGES } from "../lib/stages";

const input =
  "w-full rounded-md border border-slate-300 bg-white px-2 py-1 text-sm dark:border-slate-700 dark:bg-slate-900";

export function ApplicationPanel({ jobId, application }: { jobId: number; application: Application | null }) {
  const start = useStartApplication();
  const update = useUpdateApplication();
  const [cv, setCv] = useState(application?.cv_version ?? "");
  const [action, setAction] = useState(application?.next_action ?? "");
  const [due, setDue] = useState(application?.next_action_on ?? "");

  if (!application) {
    return (
      <div className="space-y-2 text-sm">
        <p className="text-slate-600 dark:text-slate-400">Not on your tracker yet.</p>
        <button
          type="button"
          disabled={start.isPending}
          onClick={() => {
            start.mutate(jobId);
          }}
          className="rounded-md bg-sky-600 px-3 py-1.5 font-medium text-white disabled:opacity-50"
        >
          Add to tracker
        </button>
      </div>
    );
  }

  const save = (patch: Parameters<typeof update.mutate>[0]["update"]) => {
    update.mutate({ id: application.id, update: patch });
  };

  return (
    <div className="space-y-3 text-sm">
      <label className="block space-y-1">
        <span className="font-medium">Stage</span>
        <select
          value={application.status}
          onChange={(event) => {
            save({ status: event.target.value as ApplicationStatus });
          }}
          className={input}
        >
          {STAGES.map((stage) => (
            <option key={stage.status} value={stage.status}>
              {stage.label}
            </option>
          ))}
        </select>
      </label>

      <form
        className="space-y-2"
        onSubmit={(event) => {
          event.preventDefault();
          save(
            action.trim()
              ? { cv_version: cv, next_action: action.trim(), next_action_on: due || null }
              : { cv_version: cv, clear_next_action: true },
          );
        }}
      >
        <label className="block space-y-1">
          <span className="font-medium">CV version</span>
          <input value={cv} onChange={(e) => { setCv(e.target.value); }} placeholder="e.g. cv-python-v3" className={input} />
        </label>
        <label className="block space-y-1">
          <span className="font-medium">Next action</span>
          <input value={action} onChange={(e) => { setAction(e.target.value); }} placeholder="e.g. Chase recruiter" className={input} />
        </label>
        <label className="block space-y-1">
          <span className="font-medium">Due</span>
          <input type="date" value={due} onChange={(e) => { setDue(e.target.value); }} className={input} />
        </label>
        <button type="submit" disabled={update.isPending} className="rounded-md bg-sky-600 px-3 py-1.5 font-medium text-white disabled:opacity-50">
          Save
        </button>
        {update.isError && <p role="alert" className="text-xs text-red-600">{update.error.message}</p>}
      </form>

      <div>
        <p className="font-medium">History</p>
        <ol className="mt-1 space-y-0.5 text-xs text-slate-600 dark:text-slate-400">
          {application.events.map((event) => (
            <li key={`${event.at}-${event.to_status}`}>
              {new Date(event.at).toLocaleDateString("en-GB")}: {capitalise(event.to_status)}
            </li>
          ))}
        </ol>
      </div>
    </div>
  );
}
