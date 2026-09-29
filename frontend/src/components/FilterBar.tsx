import { useEffect, useState } from "react";

import type { JobFilters, RemotePolicy } from "../api/types";

export type StatusView = "active" | "shortlisted" | "applied" | "dismissed" | "all";

export interface DashboardFilters {
  q: string;
  remote: RemotePolicy[];
  minScore: number | null;
  sort: NonNullable<JobFilters["sort"]>;
  view: StatusView;
  includeFiltered: boolean;
}

const REMOTE_OPTIONS: { value: RemotePolicy; label: string }[] = [
  { value: "remote", label: "Remote" },
  { value: "hybrid", label: "Hybrid" },
  { value: "onsite", label: "On-site" },
];

const control =
  "rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900";

interface Props {
  filters: DashboardFilters;
  onChange: (patch: Partial<DashboardFilters>) => void;
}

export function FilterBar({ filters, onChange }: Props) {
  const [search, setSearch] = useState(filters.q);

  // Debounce typing into the search box.
  useEffect(() => {
    if (search === filters.q) return;
    const timer = setTimeout(() => {
      onChange({ q: search });
    }, 300);
    return () => {
      clearTimeout(timer);
    };
  }, [search, filters.q, onChange]);

  return (
    <div className="flex flex-wrap items-center gap-2">
      <input
        type="search"
        placeholder="Search title, company, text…"
        aria-label="Search jobs"
        value={search}
        onChange={(event) => {
          setSearch(event.target.value);
        }}
        className={`${control} w-full sm:w-64`}
      />
      <div className="flex gap-1" role="group" aria-label="Work pattern">
        {REMOTE_OPTIONS.map((option) => {
          const active = filters.remote.includes(option.value);
          return (
            <button
              key={option.value}
              type="button"
              aria-pressed={active}
              onClick={() => {
                onChange({
                  remote: active
                    ? filters.remote.filter((value) => value !== option.value)
                    : [...filters.remote, option.value],
                });
              }}
              className={`${active ? "border-sky-600 bg-sky-600 text-white" : "border-slate-300 dark:border-slate-700"} rounded-md border px-2.5 py-1.5 text-sm`}
            >
              {option.label}
            </button>
          );
        })}
      </div>
      <select
        aria-label="Status"
        value={filters.view}
        onChange={(event) => {
          onChange({ view: event.target.value as StatusView });
        }}
        className={control}
      >
        <option value="active">New + shortlisted</option>
        <option value="shortlisted">Shortlisted</option>
        <option value="applied">Applied</option>
        <option value="dismissed">Dismissed</option>
        <option value="all">All statuses</option>
      </select>
      <select
        aria-label="Minimum score"
        value={filters.minScore ?? ""}
        onChange={(event) => {
          onChange({ minScore: event.target.value ? Number(event.target.value) : null });
        }}
        className={control}
      >
        <option value="">Any score</option>
        <option value="50">50+</option>
        <option value="60">60+</option>
        <option value="70">70+</option>
      </select>
      <select
        aria-label="Sort"
        value={filters.sort}
        onChange={(event) => {
          onChange({ sort: event.target.value as DashboardFilters["sort"] });
        }}
        className={control}
      >
        <option value="score">Best match</option>
        <option value="posted">Newest posted</option>
        <option value="first_seen">Newest found</option>
        <option value="salary">Highest salary</option>
      </select>
      <label className="flex items-center gap-1.5 text-sm">
        <input
          type="checkbox"
          checked={filters.includeFiltered}
          onChange={(event) => {
            onChange({ includeFiltered: event.target.checked });
          }}
        />
        Show excluded
      </label>
    </div>
  );
}
