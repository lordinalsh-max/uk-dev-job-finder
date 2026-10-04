import type { PreferredLocation, RemotePolicy, SavedSearch } from "../../api/types";
import { CheckboxGroup, Field, NumberField, inputClass } from "./fields";

// Remote jobs never need a location, so a location only chooses among these.
const LOCATION_POLICIES = ["onsite", "hybrid", "unknown"] as const satisfies readonly RemotePolicy[];
const POLICY_LABELS: Partial<Record<RemotePolicy, string>> = {
  onsite: "On-site",
  hybrid: "Hybrid",
  remote: "Remote",
  unknown: "Not stated",
};
// The email source ignores searches (it reads whatever alerts arrive).
const SEARCH_SOURCES = ["reed", "adzuna"] as const;

const removeButton =
  "rounded-md px-2 py-1 text-xs text-slate-500 hover:bg-red-50 hover:text-red-700 dark:hover:bg-red-950";
const addButton =
  "rounded-md border border-dashed border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800";

function update<T>(items: T[], index: number, patch: Partial<T>): T[] {
  return items.map((item, i) => (i === index ? { ...item, ...patch } : item));
}

export function LocationsEditor({
  locations,
  onChange,
}: {
  locations: PreferredLocation[];
  onChange: (locations: PreferredLocation[]) => void;
}) {
  return (
    <div className="space-y-3">
      {locations.map((location, index) => {
        // null means any pattern; an explicit list may include "remote" from an older file.
        const selected = location.remote_policies ?? [...LOCATION_POLICIES];
        const located = location.latitude != null && location.longitude != null;
        return (
          <div
            // Locations and searches have no id. Inputs are controlled, so index keys are safe.
            key={index}
            className="grid gap-3 rounded-md border border-slate-200 p-3 sm:grid-cols-[1fr_8rem_auto] dark:border-slate-800"
          >
            <Field
              label="Place"
              hint={located ? "Located" : "Will be looked up (postcodes.io) when you preview or save"}
            >
              {(ids) => (
                <input
                  {...ids}
                  value={location.name}
                  onChange={(event) => {
                    // A new name needs geocoding again.
                    onChange(update(locations, index, { name: event.target.value, latitude: null, longitude: null }));
                  }}
                  placeholder="Town, city or postcode"
                  className={inputClass}
                />
              )}
            </Field>
            <NumberField
              label="Max commute (miles)"
              value={location.max_commute_miles}
              min={1}
              onChange={(miles) => {
                onChange(update(locations, index, { max_commute_miles: miles ?? 20 }));
              }}
            />
            <div className="flex items-start justify-end">
              <button
                type="button"
                aria-label={`Remove location ${location.name || String(index + 1)}`}
                onClick={() => {
                  onChange(locations.filter((_, i) => i !== index));
                }}
                className={removeButton}
              >
                Remove
              </button>
            </div>
            <div className="sm:col-span-3">
              <CheckboxGroup
                label="Counts for"
                options={LOCATION_POLICIES}
                selected={selected.filter((p) => p !== "remote")}
                labels={POLICY_LABELS}
                onChange={(policies) => {
                  const all = LOCATION_POLICIES.every((p) => policies.includes(p));
                  onChange(update(locations, index, { remote_policies: all ? null : policies }));
                }}
              />
            </div>
          </div>
        );
      })}
      <button
        type="button"
        onClick={() => {
          onChange([...locations, { name: "", max_commute_miles: 20, remote_policies: null }]);
        }}
        className={addButton}
      >
        Add location
      </button>
    </div>
  );
}

export function SearchesEditor({
  searches,
  onChange,
}: {
  searches: SavedSearch[];
  onChange: (searches: SavedSearch[]) => void;
}) {
  return (
    <div className="space-y-3">
      {searches.map((search, index) => (
        <div
          key={index}
          className="grid gap-3 rounded-md border border-slate-200 p-3 sm:grid-cols-2 lg:grid-cols-[10rem_1fr_10rem_7rem_8rem] dark:border-slate-800"
        >
          <Field label="Name" hint="Letters, digits, - and _">
            {(ids) => (
              <input
                {...ids}
                value={search.name}
                onChange={(event) => {
                  onChange(update(searches, index, { name: event.target.value }));
                }}
                className={inputClass}
              />
            )}
          </Field>
          <Field label="Keywords">
            {(ids) => (
              <input
                {...ids}
                value={search.keywords}
                onChange={(event) => {
                  onChange(update(searches, index, { keywords: event.target.value }));
                }}
                placeholder="python developer"
                className={inputClass}
              />
            )}
          </Field>
          <Field label="Near">
            {(ids) => (
              <input
                {...ids}
                value={search.location ?? ""}
                onChange={(event) => {
                  onChange(update(searches, index, { location: event.target.value || null }));
                }}
                placeholder="Anywhere"
                className={inputClass}
              />
            )}
          </Field>
          <NumberField
            label="Within (miles)"
            value={search.distance_miles}
            onChange={(miles) => {
              onChange(update(searches, index, { distance_miles: miles }));
            }}
          />
          <NumberField
            label="Min salary (£)"
            value={search.min_salary}
            step={1000}
            onChange={(salary) => {
              onChange(update(searches, index, { min_salary: salary }));
            }}
          />
          <div className="flex flex-wrap items-end justify-between gap-2 sm:col-span-2 lg:col-span-5">
            <CheckboxGroup
              label="Sources"
              options={SEARCH_SOURCES}
              selected={search.sources ?? [...SEARCH_SOURCES]}
              labels={{ reed: "Reed", adzuna: "Adzuna" }}
              onChange={(sources) => {
                const all = SEARCH_SOURCES.every((s) => sources.includes(s));
                onChange(update(searches, index, { sources: all ? null : sources }));
              }}
            />
            <button
              type="button"
              disabled={searches.length === 1}
              aria-label={`Remove search ${search.name || String(index + 1)}`}
              onClick={() => {
                onChange(searches.filter((_, i) => i !== index));
              }}
              className={`${removeButton} disabled:opacity-40`}
            >
              Remove
            </button>
          </div>
        </div>
      ))}
      <button
        type="button"
        onClick={() => {
          onChange([...searches, { name: `search-${String(searches.length + 1)}`, keywords: "" }]);
        }}
        className={addButton}
      >
        Add search
      </button>
    </div>
  );
}
