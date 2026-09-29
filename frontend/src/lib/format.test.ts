import { describe, expect, it } from "vitest";

import type { Salary } from "../api/types";
import { formatAge, formatSalary } from "./format";

function salary(overrides: Partial<Salary>): Salary {
  return {
    min: null,
    max: null,
    period: "annual",
    currency: "GBP",
    annual_min: null,
    annual_max: null,
    ...overrides,
  };
}

describe("formatSalary", () => {
  it.each([
    [{ min: 60000, max: 70000 }, "£60k–£70k"],
    [{ min: 75000, max: 75000 }, "£75k"],
    [{ min: 500, max: 600, period: "daily" as const }, "£500–£600/day"],
    [{ min: 45, max: 45, period: "hourly" as const }, "£45/hr"],
    [{ max: 85000 }, "up to £85k"],
    [{ min: 50000 }, "from £50k"],
    [{}, null],
  ])("%j -> %s", (fields, expected) => {
    expect(formatSalary(salary(fields))).toBe(expected);
  });
});

describe("formatAge", () => {
  const now = new Date("2026-09-29T12:00:00Z");
  it.each([
    ["2026-09-29T08:00:00Z", "today"],
    ["2026-09-28T10:00:00Z", "yesterday"],
    ["2026-09-24T12:00:00Z", "5 days ago"],
    ["2026-09-01T12:00:00Z", "4 weeks ago"],
    ["2026-09-30T12:00:00Z", "today"],
  ])("%s -> %s", (iso, expected) => {
    expect(formatAge(iso, now)).toBe(expected);
  });
});
