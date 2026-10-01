import type { components, operations } from "./schema";

type Schemas = components["schemas"];

export type JobSummary = Schemas["JobSummary"];
export type JobDetail = Schemas["JobDetail"];
export type JobPage = Schemas["JobPage"];
export type JobStatus = Schemas["JobStatus"];
export type RemotePolicy = Schemas["RemotePolicy"];
export type Salary = Schemas["Salary"];
export type ScoreBreakdown = Schemas["ScoreBreakdown"];
export type Listing = Schemas["Listing"];
export type TechSpan = Schemas["TechSpan"];
export type Preferences = Schemas["Preferences"];
export type Company = Schemas["CompanyOut"];
export type Application = Schemas["ApplicationOut"];
export type ApplicationStatus = Schemas["ApplicationStatus"];
export type ApplicationUpdate = Schemas["ApplicationUpdate"];
export type TrackerCard = Schemas["TrackerCard"];
export type ApplicationAids = Schemas["ApplicationAids"];
export type Features = Schemas["Features"];
export type JobExtraction = Schemas["JobExtraction"];

export type JobFilters = NonNullable<operations["listJobs"]["parameters"]["query"]>;
