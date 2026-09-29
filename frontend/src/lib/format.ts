import type { Salary } from "../api/types";

function money(amount: number): string {
  if (amount >= 10_000) return `£${String(Math.round(amount / 1000))}k`;
  return `£${amount.toLocaleString("en-GB", { maximumFractionDigits: 0 })}`;
}

const PERIOD_SUFFIX: Record<Salary["period"], string> = {
  annual: "",
  daily: "/day",
  hourly: "/hr",
  unknown: "",
};

/** "£60k–£70k", "£500–£600/day", "up to £85k", or null when no salary is stated. */
export function formatSalary(salary: Salary): string | null {
  const { min, max, period } = salary;
  const suffix = PERIOD_SUFFIX[period];
  if (min != null && max != null) {
    return min === max ? `${money(min)}${suffix}` : `${money(min)}–${money(max)}${suffix}`;
  }
  if (max != null) return `up to ${money(max)}${suffix}`;
  if (min != null) return `from ${money(min)}${suffix}`;
  return null;
}

/** "today", "yesterday", "3 days ago", "2 weeks ago". */
export function formatAge(iso: string, now: Date = new Date()): string {
  const days = Math.floor((now.getTime() - new Date(iso).getTime()) / 86_400_000);
  if (days <= 0) return "today";
  if (days === 1) return "yesterday";
  if (days < 14) return `${String(days)} days ago`;
  return `${String(Math.floor(days / 7))} weeks ago`;
}

export function capitalise(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}
