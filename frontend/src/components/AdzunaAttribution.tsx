/**
 * Adzuna's API terms require a "Jobs by Adzuna" credit, linked to adzuna.co.uk, wherever
 * their listings are shown. The terms describe a logo; this is a text version of it.
 */
export function AdzunaAttribution() {
  return (
    <a
      href="https://www.adzuna.co.uk"
      target="_blank"
      rel="noopener noreferrer"
      className="text-xs text-slate-500 hover:underline dark:text-slate-400"
    >
      Jobs by <span className="font-semibold text-[#2e7d32] dark:text-[#66bb6a]">Adzuna</span>
    </a>
  );
}
