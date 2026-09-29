interface Props {
  score: number | null;
  filteredOut?: boolean;
  size?: "sm" | "lg";
}

function tone(score: number): string {
  if (score >= 70) return "bg-emerald-600 text-white";
  if (score >= 50) return "bg-amber-500 text-slate-950";
  return "bg-slate-400 text-slate-950 dark:bg-slate-600 dark:text-slate-100";
}

export function ScoreBadge({ score, filteredOut = false, size = "sm" }: Props) {
  const dimensions = size === "lg" ? "size-16 text-2xl" : "size-11 text-base";
  if (score == null) {
    return (
      <span
        className={`${dimensions} inline-flex shrink-0 items-center justify-center rounded-full border border-dashed border-slate-400 text-slate-500`}
        title="Not scored yet"
      >
        –
      </span>
    );
  }
  return (
    <span
      className={`${dimensions} ${filteredOut ? "bg-slate-300 text-slate-600 line-through dark:bg-slate-800 dark:text-slate-400" : tone(score)} inline-flex shrink-0 items-center justify-center rounded-full font-semibold tabular-nums`}
      title={filteredOut ? "Excluded by your filters" : `Match score ${score.toFixed(1)}`}
    >
      {Math.round(score)}
    </span>
  );
}
