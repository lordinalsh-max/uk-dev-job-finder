import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router";

import type { ContractType, Preferences as Prefs, PreferencesSaved, RemotePolicy, Seniority } from "../api/types";
import { Panel } from "../components/Panel";
import { CheckboxGroup, Field, NumberField, TagInput, inputClass } from "../components/preferences/fields";
import { LocationsEditor, SearchesEditor } from "../components/preferences/ListEditors";
import { usePreferences } from "../hooks/useJobs";
import { usePreview, useSavePreferences, useTechNames, useValidatePreferences } from "../hooks/usePreferences";
import { capitalise } from "../lib/format";

/** The API always returns every field; the generated type marks defaulted ones optional. */
type Draft = Required<Prefs>;

const PROFILE_LIMIT = 8000;
const SENIORITIES: Seniority[] = ["intern", "junior", "mid", "senior", "lead", "principal", "head"];
const POLICIES: RemotePolicy[] = ["remote", "hybrid", "onsite", "unknown"];
const POLICY_LABELS: Record<RemotePolicy, string> = {
  remote: "Remote",
  hybrid: "Hybrid",
  onsite: "On-site",
  unknown: "Not stated",
};
const CONTRACTS: ContractType[] = ["permanent", "contract", "temporary", "unknown"];
const CONTRACT_LABELS: Record<ContractType, string> = {
  permanent: "Permanent",
  contract: "Contract",
  temporary: "Temporary",
  unknown: "Not stated",
};
const WEIGHTS = ["tech", "salary", "commute", "recency", "remote"] as const;

const button =
  "rounded-md border border-slate-300 px-3 py-1.5 text-sm font-medium hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:hover:bg-slate-800";
const primary = "rounded-md bg-sky-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-sky-700 disabled:opacity-50";

function download(prefs: Draft) {
  const blob = new Blob([`${JSON.stringify(prefs, null, 2)}\n`], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "preferences.json";
  link.click();
  URL.revokeObjectURL(url);
}

function PreviewLine({ preview, dirty }: { preview: ReturnType<typeof usePreview>; dirty: boolean }) {
  if (preview.isError) {
    return (
      <p role="alert" className="text-sm text-red-600 dark:text-red-400">
        {preview.error.message}
      </p>
    );
  }
  if (!preview.data) return <p className="text-sm text-slate-500">Checking…</p>;
  const { passed, total, currently_passing: now } = preview.data;
  const delta = passed - now;
  return (
    <p className="text-sm" aria-live="polite">
      <span className="font-semibold">{passed}</span> of {total} jobs pass
      {dirty && delta !== 0 && (
        <span className={delta > 0 ? "text-emerald-700 dark:text-emerald-400" : "text-amber-700 dark:text-amber-400"}>
          {" "}
          ({delta > 0 ? "+" : ""}
          {delta} vs saved)
        </span>
      )}
      {preview.isFetching && <span className="text-slate-500"> · updating</span>}
    </p>
  );
}

function PreferencesForm({ initial, onSaved }: { initial: Draft; onSaved: (result: PreferencesSaved) => void }) {
  const [draft, setDraft] = useState<Draft>(initial);
  const [importNote, setImportNote] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const save = useSavePreferences();
  const validate = useValidatePreferences();
  const techNames = useTechNames();
  const preview = usePreview(draft);
  const { hash } = useLocation();

  // Links such as /preferences#profile (from the job page) jump to that section.
  useEffect(() => {
    if (hash) document.getElementById(hash.slice(1))?.scrollIntoView({ block: "start" });
  }, [hash]);

  const dirty = JSON.stringify(draft) !== JSON.stringify(initial);
  const unknownTech = preview.data?.unknown_tech ?? [];
  const set = <K extends keyof Draft>(key: K, value: Draft[K]) => {
    setDraft((current) => ({ ...current, [key]: value }));
  };

  const importFile = async (file: File) => {
    setImportNote(null);
    let parsed: unknown;
    try {
      parsed = JSON.parse(await file.text());
    } catch {
      setImportNote(`${file.name} isn't valid JSON.`);
      return;
    }
    validate.mutate(parsed, {
      onSuccess: (prefs) => {
        setDraft(prefs as Draft);
        setImportNote(`Loaded ${file.name}. Review it, then save.`);
      },
      onError: (error) => {
        setImportNote(`${file.name} wasn't loaded: ${error.message}`);
      },
    });
  };

  return (
    <form
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        save.mutate(draft, { onSuccess: onSaved });
      }}
    >
      <div className="sticky top-0 z-10 -mx-4 flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-slate-50/95 px-4 py-2 backdrop-blur dark:border-slate-800 dark:bg-slate-950/95">
        <div className="space-y-0.5">
          <PreviewLine preview={preview} dirty={dirty} />
          {dirty && <p className="text-xs text-amber-700 dark:text-amber-400">Unsaved changes</p>}
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" className={button} onClick={() => fileInput.current?.click()}>
            Import JSON
          </button>
          <input
            ref={fileInput}
            type="file"
            accept="application/json,.json"
            aria-label="Import preferences file"
            className="hidden"
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.target.value = "";
              if (file) void importFile(file);
            }}
          />
          <button type="button" className={button} onClick={() => { download(draft); }}>
            Export JSON
          </button>
          <button type="button" className={button} disabled={!dirty} onClick={() => { setDraft(initial); }}>
            Discard
          </button>
          <button type="submit" className={primary} disabled={!dirty || save.isPending}>
            {save.isPending ? "Saving…" : "Save and rescore"}
          </button>
        </div>
      </div>
      {importNote && <p className="text-sm" role="status">{importNote}</p>}
      {save.isError && (
        <p role="alert" className="text-sm text-red-600 dark:text-red-400">
          Not saved: {save.error.message}
        </p>
      )}

      <Panel
        title="About you"
        id="profile"
        description={
          <>
            Used only for the tailored cover-letter plan, and sent to the LLM only when you click
            &ldquo;Generate&rdquo; on a job. Include your years of experience and main stack, two to four achievements
            with numbers, and the kind of role you want next. Leave out contact details.
          </>
        }
      >
        <textarea
          aria-label="Profile"
          value={draft.profile}
          maxLength={PROFILE_LIMIT}
          rows={10}
          onChange={(event) => {
            set("profile", event.target.value);
          }}
          placeholder="Backend developer with six years of Python…"
          className={`${inputClass} font-sans leading-relaxed`}
        />
        <p className="mt-1 text-right text-xs text-slate-500">
          {draft.profile.length.toLocaleString("en-GB")} / {PROFILE_LIMIT.toLocaleString("en-GB")}
        </p>
      </Panel>

      <Panel
        title="Locations"
        description="Jobs that aren't remote must be within the commute of at least one place that counts for their work pattern."
      >
        <div className="space-y-4">
          <LocationsEditor
            locations={draft.locations}
            onChange={(locations) => {
              set("locations", locations);
            }}
          />
          <CheckboxGroup
            label="Work patterns I'll accept"
            options={POLICIES}
            labels={POLICY_LABELS}
            selected={draft.accepted_remote_policies}
            onChange={(policies) => {
              set("accepted_remote_policies", policies);
            }}
          />
        </div>
      </Panel>

      <Panel title="Pay and contract">
        <div className="grid gap-3 sm:grid-cols-3">
          <NumberField
            label="Salary floor (£/year)"
            value={draft.salary_floor}
            step={1000}
            hint="Jobs paying less are filtered out"
            onChange={(value) => {
              set("salary_floor", value);
            }}
          />
          <NumberField
            label="Salary target (£/year)"
            value={draft.salary_target}
            step={1000}
            hint="Full marks at or above this (default 1.5 × floor)"
            onChange={(value) => {
              set("salary_target", value);
            }}
          />
          <NumberField
            label="Day-rate floor (£/day)"
            value={draft.day_rate_floor}
            step={25}
            hint="For contracts quoted per day"
            onChange={(value) => {
              set("day_rate_floor", value);
            }}
          />
        </div>
        <div className="mt-3">
          <CheckboxGroup
            label="Contract types I'll accept"
            options={CONTRACTS}
            labels={CONTRACT_LABELS}
            selected={draft.accepted_contract_types}
            onChange={(types) => {
              set("accepted_contract_types", types);
            }}
          />
        </div>
      </Panel>

      <Panel title="Tech" description="Aliases work (k8s, golang, postgres). Amber names aren't in the keyword dictionary, so they won't match job text.">
        <div className="space-y-3">
          {(
            [
              ["must_have_tech", "Must have"],
              ["nice_to_have_tech", "Nice to have"],
              ["avoid_tech", "Avoid"],
            ] as const
          ).map(([key, label]) => (
            <TagInput
              key={key}
              label={label}
              values={draft[key]}
              suggestions={techNames.data}
              warn={unknownTech}
              placeholder="e.g. Python"
              onChange={(values) => {
                set(key, values);
              }}
            />
          ))}
        </div>
      </Panel>

      <Panel title="Seniority">
        <div className="grid gap-3 sm:grid-cols-2">
          {(
            [
              ["seniority_min", "From"],
              ["seniority_max", "Up to"],
            ] as const
          ).map(([key, label]) => (
            <Field key={key} label={label}>
              {(ids) => (
                <select
                  {...ids}
                  value={draft[key] ?? ""}
                  onChange={(event) => {
                    set(key, (event.target.value || null) as Seniority | null);
                  }}
                  className={inputClass}
                >
                  <option value="">No limit</option>
                  {SENIORITIES.map((level) => (
                    <option key={level} value={level}>
                      {capitalise(level)}
                    </option>
                  ))}
                </select>
              )}
            </Field>
          ))}
        </div>
      </Panel>

      <Panel title="Exclusions">
        <div className="space-y-3">
          <TagInput
            label="Companies"
            values={draft.excluded_companies}
            onChange={(values) => {
              set("excluded_companies", values);
            }}
          />
          <TagInput
            label="Title keywords"
            values={draft.excluded_title_keywords}
            placeholder="e.g. graduate"
            onChange={(values) => {
              set("excluded_title_keywords", values);
            }}
          />
          <TagInput
            label="Phrases anywhere in the advert"
            values={draft.excluded_phrases}
            placeholder="e.g. SC clearance"
            onChange={(values) => {
              set("excluded_phrases", values);
            }}
          />
        </div>
      </Panel>

      <Panel title="Saved searches" description="What the scheduler and “Fetch now” ask Reed and Adzuna for. Alert emails are read regardless.">
        <SearchesEditor
          searches={draft.searches}
          onChange={(searches) => {
            set("searches", searches);
          }}
        />
      </Panel>

      <details className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
        <summary className="cursor-pointer text-sm font-semibold tracking-wide text-slate-500 uppercase dark:text-slate-400">
          Scoring weights and advanced
        </summary>
        <div className="mt-3 space-y-4">
          <div className="grid gap-3 sm:grid-cols-5">
            {WEIGHTS.map((name) => (
              <NumberField
                key={name}
                label={`${capitalise(name)} weight`}
                value={draft.weights[name]}
                onChange={(value) => {
                  set("weights", { ...draft.weights, [name]: value ?? 0 });
                }}
              />
            ))}
          </div>
          <div className="grid gap-3 sm:grid-cols-4">
            {POLICIES.map((policy) => (
              <NumberField
                key={policy}
                label={`${POLICY_LABELS[policy]} score (0–1)`}
                value={draft.remote_scores[policy]}
                max={1}
                step={0.1}
                onChange={(value) => {
                  set("remote_scores", { ...draft.remote_scores, [policy]: value ?? 0 });
                }}
              />
            ))}
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <NumberField
              label="Recency half-life (days)"
              value={draft.recency_half_life_days}
              min={1}
              onChange={(value) => {
                set("recency_half_life_days", value ?? 7);
              }}
            />
            <NumberField
              label="Unknown salary score (0–1)"
              value={draft.unknown_salary_score}
              max={1}
              step={0.1}
              onChange={(value) => {
                set("unknown_salary_score", value ?? 0.5);
              }}
            />
            <NumberField
              label="Unknown location score (0–1)"
              value={draft.unknown_location_score}
              max={1}
              step={0.1}
              onChange={(value) => {
                set("unknown_location_score", value ?? 0.5);
              }}
            />
          </div>
        </div>
      </details>
    </form>
  );
}

export function Preferences() {
  const { data, isPending, isError, error } = usePreferences();
  // Remount the form (fresh baseline) after each save, not on background refetches.
  const [version, setVersion] = useState(0);
  const [saved, setSaved] = useState<PreferencesSaved | null>(null);

  if (isPending) return <p className="text-sm text-slate-500">Loading preferences…</p>;
  if (isError) return <p role="alert" className="text-sm text-red-600">{error.message}</p>;

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Preferences</h1>
        <p className="text-sm text-slate-600 dark:text-slate-400">
          Everything that drives scoring, fetching and the cover-letter plan. Saving rescores every job.
        </p>
      </div>
      {saved && (
        <p role="status" className="rounded-md bg-emerald-50 px-3 py-2 text-sm text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200">
          Saved. {saved.passed} of {saved.scored} jobs pass.
          {saved.unknown_tech.length > 0 && ` Not recognised: ${saved.unknown_tech.join(", ")}.`}
        </p>
      )}
      <PreferencesForm
        key={version}
        initial={data as Draft}
        onSaved={(result) => {
          setSaved(result);
          setVersion((v) => v + 1);
        }}
      />
    </div>
  );
}
