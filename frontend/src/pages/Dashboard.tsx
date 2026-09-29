import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router";

import type { JobFilters, JobStatus, RemotePolicy } from "../api/types";
import { type DashboardFilters, FilterBar, type StatusView } from "../components/FilterBar";
import { JobCard } from "../components/JobCard";
import { useJobs } from "../hooks/useJobs";
import { useLastVisit } from "../hooks/useLastVisit";

const PAGE_SIZE = 25;

const STATUS_VIEWS: Record<StatusView, JobStatus[] | undefined> = {
  active: ["new", "shortlisted"],
  shortlisted: ["shortlisted"],
  applied: ["applied"],
  dismissed: ["dismissed"],
  all: undefined,
};
const SORTS = new Set(["score", "posted", "salary", "first_seen"]);
const REMOTES = new Set(["remote", "hybrid", "onsite", "unknown"]);

function readFilters(params: URLSearchParams): DashboardFilters & { page: number } {
  const sort = params.get("sort") ?? "score";
  const view = params.get("view") ?? "active";
  const minScore = Number(params.get("min_score"));
  return {
    q: params.get("q") ?? "",
    remote: params.getAll("remote").filter((r) => REMOTES.has(r)) as RemotePolicy[],
    minScore: minScore > 0 ? minScore : null,
    sort: (SORTS.has(sort) ? sort : "score") as DashboardFilters["sort"],
    view: (view in STATUS_VIEWS ? view : "active") as StatusView,
    includeFiltered: params.get("excluded") === "1",
    page: Math.max(0, Number(params.get("page")) || 0),
  };
}

function writeFilters(filters: DashboardFilters & { page: number }): URLSearchParams {
  const params = new URLSearchParams();
  if (filters.q) params.set("q", filters.q);
  filters.remote.forEach((r) => {
    params.append("remote", r);
  });
  if (filters.minScore != null) params.set("min_score", String(filters.minScore));
  if (filters.sort !== "score") params.set("sort", filters.sort);
  if (filters.view !== "active") params.set("view", filters.view);
  if (filters.includeFiltered) params.set("excluded", "1");
  if (filters.page > 0) params.set("page", String(filters.page));
  return params;
}

export function Dashboard() {
  const [params, setParams] = useSearchParams();
  const filters = useMemo(() => readFilters(params), [params]);
  const lastVisit = useLastVisit();

  const onChange = useCallback(
    (patch: Partial<DashboardFilters>) => {
      setParams(writeFilters({ ...readFilters(params), ...patch, page: 0 }), { replace: true });
    },
    [params, setParams],
  );
  const goToPage = (page: number) => {
    setParams(writeFilters({ ...filters, page }));
    window.scrollTo({ top: 0 });
  };

  const query: JobFilters = {
    q: filters.q || undefined,
    remote: filters.remote.length ? filters.remote : undefined,
    min_score: filters.minScore ?? undefined,
    status: STATUS_VIEWS[filters.view],
    sort: filters.sort,
    include_filtered: filters.includeFiltered || undefined,
    limit: PAGE_SIZE,
    offset: filters.page * PAGE_SIZE,
  };
  const { data, isPending, isError, error, isFetching } = useJobs(query);

  const isNew = (firstSeen: string) =>
    lastVisit != null && new Date(firstSeen) > lastVisit;
  const newCount = data?.items.filter((job) => isNew(job.first_seen_at)).length ?? 0;
  const lastPage = data ? Math.max(0, Math.ceil(data.total / PAGE_SIZE) - 1) : 0;

  return (
    <section className="space-y-4">
      <FilterBar filters={filters} onChange={onChange} />

      <p className="text-sm text-slate-600 dark:text-slate-400" aria-live="polite">
        {isPending
          ? "Loading jobs…"
          : data
            ? `${String(data.total)} job${data.total === 1 ? "" : "s"}` +
              (newCount ? ` · ${String(newCount)} new since your last visit` : "") +
              (isFetching ? " · updating…" : "")
            : null}
      </p>

      {isError && (
        <p role="alert" className="rounded-md bg-red-50 p-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {error.message}
        </p>
      )}

      {data && data.items.length === 0 && (
        <p className="rounded-lg border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500 dark:border-slate-700">
          No jobs match. Try loosening the filters, or run an ingest:{" "}
          <code className="font-mono">uv run jobfinder ingest --source all</code>
        </p>
      )}

      <ul className="space-y-3">
        {data?.items.map((job) => (
          <li key={job.id}>
            <JobCard job={job} isNew={isNew(job.first_seen_at)} />
          </li>
        ))}
      </ul>

      {data && lastPage > 0 && (
        <nav className="flex items-center justify-between text-sm" aria-label="Pagination">
          <button
            type="button"
            disabled={filters.page === 0}
            onClick={() => {
              goToPage(filters.page - 1);
            }}
            className="rounded-md border border-slate-300 px-3 py-1.5 disabled:opacity-40 dark:border-slate-700"
          >
            Previous
          </button>
          <span>
            Page {filters.page + 1} of {lastPage + 1}
          </span>
          <button
            type="button"
            disabled={filters.page >= lastPage}
            onClick={() => {
              goToPage(filters.page + 1);
            }}
            className="rounded-md border border-slate-300 px-3 py-1.5 disabled:opacity-40 dark:border-slate-700"
          >
            Next
          </button>
        </nav>
      )}
    </section>
  );
}
