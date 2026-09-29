import { useHealth } from "../hooks/useHealth";

export function HealthStatus() {
  const { data, isPending, isError } = useHealth();

  let dot = "bg-slate-400";
  let label = "Checking backend…";
  if (isError) {
    dot = "bg-red-500";
    label = "Backend unreachable";
  } else if (!isPending) {
    dot = "bg-emerald-500";
    label = `Backend ${data.status} · v${data.version}`;
  }

  return (
    <div
      role="status"
      className="inline-flex items-center gap-2 rounded-full border border-slate-200 px-3 py-1 text-sm dark:border-slate-800"
    >
      <span className={`size-2 rounded-full ${dot}`} aria-hidden="true" />
      {label}
    </div>
  );
}
