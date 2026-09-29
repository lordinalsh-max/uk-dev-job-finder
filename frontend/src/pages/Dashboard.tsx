import { HealthStatus } from "../components/HealthStatus";

export function Dashboard() {
  return (
    <section className="space-y-4">
      <HealthStatus />
      <p className="text-sm text-slate-500 dark:text-slate-400">
        No jobs yet. Sources arrive in Phase 1.
      </p>
    </section>
  );
}
