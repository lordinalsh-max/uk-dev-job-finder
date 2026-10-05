import type { ReactNode } from "react";

import type { SourceHealth, SystemStatus } from "../api/types";
import { Panel } from "../components/Panel";
import { useSystemStatus } from "../hooks/useSystemStatus";
import { formatAge } from "../lib/format";

const SOURCE_LABELS: Record<string, string> = { reed: "Reed", adzuna: "Adzuna", email: "Alert emails" };

const STATE: Record<SourceHealth["state"], { label: string; className: string }> = {
  ok: { label: "Healthy", className: "bg-emerald-100 text-emerald-900 dark:bg-emerald-900/40 dark:text-emerald-200" },
  failing: { label: "Failing", className: "bg-red-100 text-red-900 dark:bg-red-900/40 dark:text-red-200" },
  stale: { label: "No recent data", className: "bg-amber-100 text-amber-900 dark:bg-amber-900/40 dark:text-amber-200" },
  backing_off: { label: "Backing off", className: "bg-amber-100 text-amber-900 dark:bg-amber-900/40 dark:text-amber-200" },
  never_run: { label: "Not run yet", className: "bg-slate-100 dark:bg-slate-800" },
  not_configured: { label: "Not configured", className: "bg-slate-100 dark:bg-slate-800" },
};

function when(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" }) : "never";
}

function ago(iso: string | null): string {
  return iso ? `${formatAge(iso)} (${when(iso)})` : "never";
}

function Badge({ ok, children }: { ok: boolean; children: ReactNode }) {
  return (
    <span
      className={`rounded px-1.5 py-0.5 text-xs font-medium ${
        ok ? STATE.ok.className : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
      }`}
    >
      {children}
    </span>
  );
}

function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
      {rows.map(([label, value]) => (
        <div key={label} className="contents">
          <dt className="text-slate-500 dark:text-slate-400">{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function SourceCard({ source }: { source: SourceHealth }) {
  const state = STATE[source.state];
  return (
    <article
      aria-label={SOURCE_LABELS[source.name] ?? source.name}
      className="space-y-2 rounded-md border border-slate-200 p-3 dark:border-slate-800"
    >
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-semibold">{SOURCE_LABELS[source.name] ?? source.name}</h3>
        <span className={`rounded px-1.5 py-0.5 text-xs font-medium ${state.className}`}>{state.label}</span>
      </div>
      {source.problem && <p className="text-sm text-slate-600 dark:text-slate-400">{source.problem}</p>}
      {source.last_error && (
        <p className="rounded bg-red-50 px-2 py-1 font-mono text-xs break-words text-red-900 dark:bg-red-950 dark:text-red-200">
          {source.last_error}
        </p>
      )}
      <Facts
        rows={[
          ["Last run", source.last_run_at ? `${ago(source.last_run_at)}, ${source.last_status ?? ""}` : "never"],
          ["Last success", ago(source.last_success_at)],
          ...(source.consecutive_failures
            ? ([["Failures in a row", String(source.consecutive_failures)]] as [string, ReactNode][])
            : []),
          ...(source.backoff_until
            ? ([["Retries after", when(source.backoff_until)]] as [string, ReactNode][])
            : []),
          [
            "Last 7 days",
            `${String(source.runs_7d)} runs, ${String(source.failed_7d)} failed, ${String(source.new_7d)} new jobs`,
          ],
        ]}
      />
    </article>
  );
}

function schedulerSummary(scheduler: SystemStatus["scheduler"]): { ok: boolean; text: string } {
  if (!scheduler.enabled) return { ok: false, text: "Scheduler off (ENABLE_SCHEDULER)" };
  if (scheduler.running_elsewhere) return { ok: true, text: "Scheduled by another process" };
  if (!scheduler.running_here) return { ok: false, text: "Not scheduling in this process" };
  const when = scheduler.times.length
    ? `Fetching daily at ${scheduler.times.join(" and ")}`
    : `Fetching every ${String(scheduler.interval_hours)}h`;
  return { ok: true, text: when };
}

function Integrations({ status }: { status: SystemStatus }) {
  const { companies_house: ch, llm, scheduler, backups } = status;
  const spentShare = llm.monthly_budget_usd > 0 ? Math.min(1, llm.spent_this_month_usd / llm.monthly_budget_usd) : 0;
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <Panel title="Companies House">
        <div className="space-y-2">
          <Badge ok={ch.configured}>{ch.configured ? "Configured" : "Not configured (COMPANIES_HOUSE_API_KEY)"}</Badge>
          {ch.key_warning && (
            <p role="alert" className="rounded bg-amber-50 px-2 py-1 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-200">
              {ch.key_warning}
            </p>
          )}
          <Facts
            rows={[
              ["Matched", String(ch.matched)],
              ["Not found", String(ch.not_found)],
              ["Errors", String(ch.errors)],
              ["Waiting", String(ch.pending)],
              ["Last lookup", ago(ch.last_lookup_at)],
            ]}
          />
        </div>
      </Panel>
      <Panel title="LLM">
        <div className="space-y-2">
          <Badge ok={llm.configured}>{llm.configured ? `On (${llm.model})` : "Off (ENABLE_LLM and ANTHROPIC_API_KEY)"}</Badge>
          <div>
            <p className="text-sm">
              ${llm.spent_this_month_usd.toFixed(2)} of ${llm.monthly_budget_usd.toFixed(2)} this month
            </p>
            <div
              role="meter"
              aria-label="LLM budget used"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(spentShare * 100)}
              className="mt-1 h-2 overflow-hidden rounded bg-slate-200 dark:bg-slate-800"
            >
              <div
                className={`h-full ${spentShare >= 0.9 ? "bg-red-500" : "bg-sky-500"}`}
                style={{ width: `${String(spentShare * 100)}%` }}
              />
            </div>
          </div>
          <Facts
            rows={[
              ["Calls this month", String(llm.calls_this_month)],
              ["Failed or refused", String(llm.failed_calls_this_month)],
            ]}
          />
        </div>
      </Panel>
      <Panel title="Scheduler and notifications">
        <div className="space-y-2">
          <div className="flex flex-wrap gap-2">
            <Badge ok={schedulerSummary(scheduler).ok}>{schedulerSummary(scheduler).text}</Badge>
            <Badge ok={status.notifications}>{status.notifications ? "ntfy notifications on" : "Notifications off"}</Badge>
          </div>
          <Facts
            rows={[
              ["Next fetch", scheduler.next_run ? when(scheduler.next_run) : "only on demand"],
              [
                "Last scheduled fetch",
                scheduler.last_cycle_at
                  ? `${ago(scheduler.last_cycle_at)}${scheduler.last_cycle_outcome === "error" ? ", failed" : ""}`
                  : "never",
              ],
              ...(scheduler.times.length ? ([["Time zone", scheduler.timezone]] as [string, ReactNode][]) : []),
            ]}
          />
          {scheduler.last_cycle_error && (
            <p className="rounded bg-red-50 px-2 py-1 font-mono text-xs break-words text-red-900 dark:bg-red-950 dark:text-red-200">
              {scheduler.last_cycle_error}
            </p>
          )}
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Fetches only run while this PC is on. A missed time runs within a few minutes of it waking.
          </p>
        </div>
      </Panel>
      <Panel title="Backups">
        <div className="space-y-2">
          <Badge ok={backups.automatic}>
            {backups.automatic
              ? `Every ${String(backups.interval_hours)}h, keeping ${String(backups.keep)}`
              : "Automatic backups off"}
          </Badge>
          <Facts
            rows={[
              ["Latest", ago(backups.latest_at)],
              ...(backups.latest_size_bytes != null
                ? ([["Size", `${(backups.latest_size_bytes / 1e6).toFixed(1)} MB`]] as [string, ReactNode][])
                : []),
              ["Backups kept", String(backups.count)],
              ["Folder", <code key="dir" className="text-xs break-all">{backups.directory}</code>],
            ]}
          />
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Take one now with <code>uv run jobfinder backup</code>.
          </p>
        </div>
      </Panel>
    </div>
  );
}

export function Status() {
  const { data, isPending, isError, error } = useSystemStatus();
  if (isPending) return <p className="text-sm text-slate-500">Loading status…</p>;
  if (isError) return <p role="alert" className="text-sm text-red-600">{error.message}</p>;
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Status</h1>
      <Panel title="Job sources">
        <div className="grid gap-3 md:grid-cols-3">
          {data.sources.map((source) => (
            <SourceCard key={source.name} source={source} />
          ))}
        </div>
      </Panel>
      <Integrations status={data} />
    </div>
  );
}
