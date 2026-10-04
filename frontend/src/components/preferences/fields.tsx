import { useId, useState } from "react";
import type { ReactNode } from "react";

export const inputClass =
  "w-full rounded-md border border-slate-300 bg-white px-2 py-1 text-sm dark:border-slate-700 dark:bg-slate-900";

/** A labelled control. `children` receives the ids to put on the control, so the hint is
 * its description rather than part of its name. */
export function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: ReactNode;
  children: (ids: { id: string; "aria-describedby"?: string }) => ReactNode;
}) {
  const id = useId();
  const hintId = useId();
  return (
    <div className="space-y-1 text-sm">
      <label htmlFor={id} className="block font-medium">
        {label}
      </label>
      {children({ id, "aria-describedby": hint ? hintId : undefined })}
      {hint && (
        <p id={hintId} className="text-xs text-slate-500 dark:text-slate-400">
          {hint}
        </p>
      )}
    </div>
  );
}

/** A number input whose empty state is null ("not set"). */
export function NumberField({
  label,
  value,
  onChange,
  hint,
  min = 0,
  max,
  step = 1,
  placeholder = "Not set",
}: {
  label: string;
  value: number | null | undefined;
  onChange: (value: number | null) => void;
  hint?: ReactNode;
  min?: number;
  max?: number;
  step?: number;
  placeholder?: string;
}) {
  return (
    <Field label={label} hint={hint}>
      {(ids) => (
        <input
          {...ids}
          type="number"
          inputMode="decimal"
          min={min}
          max={max}
          step={step}
          value={value ?? ""}
          placeholder={placeholder}
          onChange={(event) => {
            const raw = event.target.value;
            onChange(raw === "" ? null : Number(raw));
          }}
          className={inputClass}
        />
      )}
    </Field>
  );
}

/** Free-text list as removable chips. Enter or comma adds; Backspace on empty removes. */
export function TagInput({
  label,
  values,
  onChange,
  suggestions,
  placeholder = "Type and press Enter",
  hint,
  warn = [],
}: {
  label: string;
  values: string[];
  onChange: (values: string[]) => void;
  suggestions?: string[];
  placeholder?: string;
  hint?: ReactNode;
  warn?: string[];
}) {
  const [text, setText] = useState("");
  const inputId = useId();
  const listId = useId();

  const add = (raw: string) => {
    const items = raw
      .split(",")
      .map((item) => item.trim())
      .filter(Boolean);
    const next = [...values];
    for (const item of items) {
      if (!next.some((existing) => existing.toLowerCase() === item.toLowerCase())) next.push(item);
    }
    if (next.length !== values.length) onChange(next);
    setText("");
  };

  return (
    <div className="space-y-1 text-sm">
      <label htmlFor={inputId} className="font-medium">
        {label}
      </label>
      <div className="flex flex-wrap items-center gap-1 rounded-md border border-slate-300 bg-white px-1.5 py-1 dark:border-slate-700 dark:bg-slate-900">
        {values.map((value) => {
          const flagged = warn.includes(value);
          return (
            <span
              key={value}
              title={flagged ? "Not in the keyword dictionary, so it won't match job text" : undefined}
              className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs ${
                flagged
                  ? "bg-amber-100 text-amber-900 dark:bg-amber-900/40 dark:text-amber-200"
                  : "bg-slate-100 dark:bg-slate-800"
              }`}
            >
              {value}
              <button
                type="button"
                aria-label={`Remove ${value}`}
                onClick={() => {
                  onChange(values.filter((v) => v !== value));
                }}
                className="text-slate-500 hover:text-red-600"
              >
                ×
              </button>
            </span>
          );
        })}
        <input
          id={inputId}
          list={suggestions ? listId : undefined}
          value={text}
          placeholder={values.length ? "" : placeholder}
          onChange={(event) => {
            const value = event.target.value;
            if (value.endsWith(",")) add(value);
            else setText(value);
          }}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              add(text);
            } else if (event.key === "Backspace" && !text && values.length) {
              onChange(values.slice(0, -1));
            }
          }}
          onBlur={() => {
            if (text.trim()) add(text);
          }}
          className="min-w-32 flex-1 bg-transparent px-1 py-0.5 outline-none"
        />
        {suggestions && (
          <datalist id={listId}>
            {suggestions.map((name) => (
              <option key={name} value={name} />
            ))}
          </datalist>
        )}
      </div>
      {hint && <p className="text-xs text-slate-500 dark:text-slate-400">{hint}</p>}
    </div>
  );
}

/** Checkboxes for a subset of `options`. */
export function CheckboxGroup<T extends string>({
  label,
  options,
  selected,
  onChange,
  labels,
}: {
  label: string;
  options: readonly T[];
  selected: readonly T[];
  onChange: (selected: T[]) => void;
  labels?: Partial<Record<T, string>>;
}) {
  return (
    <fieldset className="space-y-1 text-sm">
      <legend className="font-medium">{label}</legend>
      <div className="flex flex-wrap gap-x-4 gap-y-1">
        {options.map((option) => (
          <label key={option} className="inline-flex items-center gap-1.5">
            <input
              type="checkbox"
              checked={selected.includes(option)}
              onChange={(event) => {
                onChange(
                  event.target.checked
                    ? options.filter((o) => o === option || selected.includes(o))
                    : selected.filter((o) => o !== option),
                );
              }}
            />
            {labels?.[option] ?? option}
          </label>
        ))}
      </div>
    </fieldset>
  );
}
