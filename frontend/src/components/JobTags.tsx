import type { JobSummary } from "../api/types";
import { useTechPreferences } from "../hooks/useJobs";
import { capitalise, formatSalary } from "../lib/format";
import { Tag } from "./Tag";

const REMOTE_LABEL: Record<JobSummary["remote_policy"], string | null> = {
  remote: "Remote",
  hybrid: "Hybrid",
  onsite: "On-site",
  unknown: null,
};

export function JobTags({ job, maxTech = 8 }: { job: JobSummary; maxTech?: number }) {
  const { wanted, avoided } = useTechPreferences();
  const salary = formatSalary(job.salary);
  const remote = REMOTE_LABEL[job.remote_policy];
  // Preferred tech first, so the chips that matter survive truncation.
  const tech = [...job.tech_stack].sort(
    (a, b) => Number(wanted.has(b)) - Number(wanted.has(a)),
  );

  return (
    <div className="flex flex-wrap gap-1.5">
      <Tag tone={salary ? "info" : "neutral"}>{salary ?? "Salary not stated"}</Tag>
      {job.is_agency && <Tag tone="bad">Agency</Tag>}
      {job.location && <Tag>{job.location}</Tag>}
      {remote && <Tag tone={job.remote_policy === "remote" ? "good" : "neutral"}>{remote}</Tag>}
      {job.contract_type !== "unknown" && <Tag>{capitalise(job.contract_type)}</Tag>}
      {job.seniority && <Tag>{capitalise(job.seniority)}</Tag>}
      {tech.slice(0, maxTech).map((name) => (
        <Tag key={name} tone={wanted.has(name) ? "good" : avoided.has(name) ? "bad" : "neutral"}>
          {name}
        </Tag>
      ))}
      {tech.length > maxTech && <Tag>+{tech.length - maxTech}</Tag>}
    </div>
  );
}
