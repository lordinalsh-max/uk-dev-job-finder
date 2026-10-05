import { useState } from "react";
import type { ReactNode } from "react";

import type { JobDetail } from "../api/types";
import { useSetAdvert } from "../hooks/useJobs";

// Sources whose listings come from alert emails, which only carry a snippet.
const SNIPPET_ONLY = new Set(["linkedin", "indeed"]);
const SOURCE_NAMES: Record<string, string> = { linkedin: "LinkedIn", indeed: "Indeed" };

const button =
  "rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:hover:bg-slate-800";
const primary =
  "rounded-md bg-sky-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-sky-700 disabled:opacity-50";

/**
 * The description panel's body: the advert (`children`), plus pasting the full text for jobs
 * that only arrived as an alert-email snippet, editing it, and reverting to the original.
 */
export function AdvertEditor({ job, children }: { job: JobDetail; children: ReactNode }) {
  const save = useSetAdvert(job.id);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [confirmRevert, setConfirmRevert] = useState(false);

  const snippetOnly = !job.description_pasted && job.sources.every((source) => SNIPPET_ONLY.has(source));
  const showEditor = editing || snippetOnly;
  const boardName = SOURCE_NAMES[job.sources[0] ?? ""] ?? "the job board";
  const notice = save.data?.notice;

  const status = (
    <>
      {save.isError && (
        <p role="alert" className="text-sm text-red-600 dark:text-red-400">
          Not saved: {save.error.message}
        </p>
      )}
      {notice && (
        <p role="status" className="rounded bg-amber-50 px-2 py-1 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-200">
          {notice}
        </p>
      )}
    </>
  );

  if (showEditor) {
    return (
      <form
        className="space-y-2"
        onSubmit={(event) => {
          event.preventDefault();
          save.mutate(draft, {
            onSuccess: () => {
              setEditing(false);
              setDraft("");
            },
          });
        }}
      >
        {snippetOnly && !editing && (
          <div className="space-y-1 text-sm">
            <p>
              This job came from a {boardName} alert email, which only has a snippet, so the requirements
              checklist, cover-letter aids and tech matching have little to go on.{" "}
              <a href={job.url} target="_blank" rel="noreferrer" className="font-medium text-sky-700 hover:underline dark:text-sky-400">
                Open the posting
              </a>
              , copy the full description, and paste it here.
            </p>
            {job.description && (
              <p className="text-xs text-slate-500 dark:text-slate-400">Snippet from the alert: {job.description}</p>
            )}
          </div>
        )}
        <label htmlFor="advert-text" className="block text-sm font-medium">
          Advert text
        </label>
        <textarea
          id="advert-text"
          rows={12}
          value={draft}
          onChange={(event) => {
            setDraft(event.target.value);
          }}
          placeholder="Paste the job description: responsibilities, requirements, benefits…"
          className="w-full rounded-md border border-slate-300 bg-white p-2 text-sm dark:border-slate-700 dark:bg-slate-900"
        />
        <div className="flex flex-wrap items-center gap-2">
          <button type="submit" disabled={!draft.trim() || save.isPending} className={primary}>
            {save.isPending ? "Saving and rescoring…" : "Save advert"}
          </button>
          {editing && (
            <button
              type="button"
              className={button}
              onClick={() => {
                setEditing(false);
                setDraft("");
              }}
            >
              Cancel
            </button>
          )}
        </div>
        {status}
      </form>
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        {job.description_pasted && (
          <span className="rounded bg-sky-100 px-1.5 py-0.5 text-xs font-medium text-sky-900 dark:bg-sky-900/40 dark:text-sky-200">
            Pasted by you
          </span>
        )}
        <button
          type="button"
          className={button}
          onClick={() => {
            setDraft(job.description);
            setEditing(true);
            setConfirmRevert(false);
          }}
        >
          Edit advert text
        </button>
        {job.description_pasted &&
          (confirmRevert ? (
            <span className="flex items-center gap-2 text-xs">
              Discard your pasted text?
              <button
                type="button"
                className={button}
                disabled={save.isPending}
                onClick={() => {
                  save.mutate(null, {
                    onSuccess: () => {
                      setConfirmRevert(false);
                    },
                  });
                }}
              >
                Yes, revert
              </button>
              <button
                type="button"
                className={button}
                onClick={() => {
                  setConfirmRevert(false);
                }}
              >
                Keep it
              </button>
            </span>
          ) : (
            <button
              type="button"
              className={button}
              onClick={() => {
                setConfirmRevert(true);
              }}
            >
              Revert to original
            </button>
          ))}
      </div>
      {status}
      {children}
    </div>
  );
}
