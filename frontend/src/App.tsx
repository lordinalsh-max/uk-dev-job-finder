import { Link, Route, Routes } from "react-router";

import { HealthStatus } from "./components/HealthStatus";
import { IngestControl } from "./components/IngestControl";
import { Dashboard } from "./pages/Dashboard";
import { JobDetail } from "./pages/JobDetail";

function NotFound() {
  return (
    <p className="text-sm">
      Page not found.{" "}
      <Link to="/" className="text-sky-700 hover:underline dark:text-sky-400">
        Back to jobs
      </Link>
    </p>
  );
}

export function App() {
  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <header className="border-b border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3">
          <Link to="/" className="text-lg font-semibold">
            Job Finder
          </Link>
          <div className="flex flex-wrap items-center justify-end gap-3">
            <IngestControl />
            <HealthStatus />
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-6">
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/jobs/:id" element={<JobDetail />} />
          <Route path="*" element={<NotFound />} />
        </Routes>
      </main>
    </div>
  );
}
