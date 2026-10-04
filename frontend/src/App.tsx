import { Link, NavLink, Route, Routes } from "react-router";

import { HealthStatus } from "./components/HealthStatus";
import { IngestControl } from "./components/IngestControl";
import { Dashboard } from "./pages/Dashboard";
import { JobDetail } from "./pages/JobDetail";
import { Preferences } from "./pages/Preferences";
import { Status } from "./pages/Status";
import { Tracker } from "./pages/Tracker";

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

const navLink = ({ isActive }: { isActive: boolean }) =>
  `rounded-md px-2.5 py-1 text-sm font-medium ${isActive ? "bg-slate-200 dark:bg-slate-800" : "hover:bg-slate-100 dark:hover:bg-slate-800"}`;

export function App() {
  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <header className="border-b border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="flex items-center gap-4">
            <Link to="/" className="text-lg font-semibold">
              Job Finder
            </Link>
            <nav className="flex gap-1" aria-label="Main">
              <NavLink to="/" end className={navLink}>
                Jobs
              </NavLink>
              <NavLink to="/tracker" className={navLink}>
                Tracker
              </NavLink>
              <NavLink to="/preferences" className={navLink}>
                Preferences
              </NavLink>
              <NavLink to="/status" className={navLink}>
                Status
              </NavLink>
            </nav>
          </div>
          <div className="flex flex-wrap items-center justify-end gap-3">
            <IngestControl />
            <HealthStatus />
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-7xl px-4 py-6">
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/tracker" element={<Tracker />} />
          <Route path="/preferences" element={<Preferences />} />
          <Route path="/status" element={<Status />} />
          <Route path="/jobs/:id" element={<JobDetail />} />
          <Route path="*" element={<NotFound />} />
        </Routes>
      </main>
    </div>
  );
}
