import type { ReactNode } from "react";

export function Panel({
  title,
  id,
  description,
  children,
}: {
  title: string;
  id?: string;
  description?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section
      id={id}
      aria-label={title}
      className="scroll-mt-36 rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900"
    >
      <h2 className="mb-3 text-sm font-semibold tracking-wide text-slate-500 uppercase dark:text-slate-400">
        {title}
      </h2>
      {description && <div className="-mt-1 mb-3 text-sm text-slate-600 dark:text-slate-400">{description}</div>}
      {children}
    </section>
  );
}
