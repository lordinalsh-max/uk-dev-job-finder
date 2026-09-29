import type { ReactNode } from "react";

import type { TechSpan } from "../api/types";

interface Props {
  text: string;
  spans: TechSpan[];
  wanted: Set<string>;
  avoided: Set<string>;
}

/** The description with tech mentions marked: preferred in green, avoided in red, others subtle. */
export function HighlightedDescription({ text, spans, wanted, avoided }: Props) {
  const parts: ReactNode[] = [];
  let cursor = 0;
  for (const span of spans) {
    if (span.start < cursor || span.end > text.length) continue; // defensive: spans are sorted
    parts.push(text.slice(cursor, span.start));
    const tone = wanted.has(span.tech)
      ? "bg-emerald-200 text-emerald-950 dark:bg-emerald-900 dark:text-emerald-100"
      : avoided.has(span.tech)
        ? "bg-red-200 text-red-950 dark:bg-red-900 dark:text-red-100"
        : "bg-slate-200 dark:bg-slate-700";
    parts.push(
      <mark key={span.start} className={`${tone} rounded px-0.5`} title={span.tech}>
        {text.slice(span.start, span.end)}
      </mark>,
    );
    cursor = span.end;
  }
  parts.push(text.slice(cursor));

  return <div className="text-sm leading-relaxed whitespace-pre-wrap">{parts}</div>;
}
