import type { ScoreBreakdown } from "../api/types";
import { capitalise } from "../lib/format";

export function ScoreBreakdownPanel({ breakdown }: { breakdown: ScoreBreakdown }) {
  const factors = Object.entries(breakdown.factors);
  const totalWeight = factors.reduce((sum, [, f]) => sum + f.weight, 0);

  return (
    <div className="space-y-3">
      {!breakdown.passed && (
        <div role="note" className="rounded-md bg-red-50 p-3 text-sm text-red-800 dark:bg-red-950 dark:text-red-300">
          <p className="font-medium">Excluded by your filters:</p>
          <ul className="mt-1 list-disc pl-5">
            {breakdown.excluded_by.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        </div>
      )}
      <dl className="space-y-2.5">
        {factors.map(([name, factor]) => {
          const max = totalWeight ? (100 * factor.weight) / totalWeight : 0;
          return (
            <div key={name}>
              <div className="flex items-baseline justify-between gap-2 text-sm">
                <dt className="font-medium">{capitalise(name)}</dt>
                <dd className="tabular-nums text-slate-600 dark:text-slate-400">
                  {factor.points.toFixed(1)} / {max.toFixed(0)}
                </dd>
              </div>
              <div
                className="mt-1 h-1.5 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800"
                role="meter"
                aria-label={`${name} score`}
                aria-valuemin={0}
                aria-valuemax={1}
                aria-valuenow={factor.score}
              >
                <div className="h-full rounded-full bg-sky-600" style={{ width: `${String(factor.score * 100)}%` }} />
              </div>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">{factor.detail}</p>
            </div>
          );
        })}
      </dl>
    </div>
  );
}
