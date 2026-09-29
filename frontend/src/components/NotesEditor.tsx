import { useState } from "react";

import { useUpdateJob } from "../hooks/useJobs";

export function NotesEditor({ jobId, notes }: { jobId: number; notes: string }) {
  const [draft, setDraft] = useState(notes);
  const update = useUpdateJob(jobId);
  const dirty = draft !== notes;

  return (
    <form
      className="space-y-2"
      onSubmit={(event) => {
        event.preventDefault();
        update.mutate({ notes: draft });
      }}
    >
      <label htmlFor="notes" className="text-sm font-medium">
        Notes
      </label>
      <textarea
        id="notes"
        rows={4}
        value={draft}
        onChange={(event) => {
          setDraft(event.target.value);
        }}
        placeholder="Who to contact, what to mention, deadlines…"
        className="w-full rounded-md border border-slate-300 bg-white p-2 text-sm dark:border-slate-700 dark:bg-slate-900"
      />
      <div className="flex items-center gap-2">
        <button
          type="submit"
          disabled={!dirty || update.isPending}
          className="rounded-md bg-sky-600 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-40"
        >
          {update.isPending ? "Saving…" : "Save notes"}
        </button>
        {update.isSuccess && !dirty && <span className="text-xs text-slate-500">Saved</span>}
        {update.isError && (
          <span role="alert" className="text-xs text-red-600">
            Couldn't save. Try again.
          </span>
        )}
      </div>
    </form>
  );
}
