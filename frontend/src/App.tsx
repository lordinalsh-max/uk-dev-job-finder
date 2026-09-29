import { Dashboard } from "./pages/Dashboard";

export function App() {
  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <header className="border-b border-slate-200 px-4 py-3 dark:border-slate-800">
        <h1 className="text-lg font-semibold">Job Finder</h1>
      </header>
      <main className="mx-auto max-w-5xl px-4 py-6">
        <Dashboard />
      </main>
    </div>
  );
}
