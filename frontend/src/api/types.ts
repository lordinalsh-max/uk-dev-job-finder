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
export type PreferredLocation = Schemas["PreferredLocation"];
export type SavedSearch = Schemas["SavedSearch"];
export type ScoringWeights = Schemas["ScoringWeights"];
export type Seniority = Schemas["Seniority"];
export type ContractType = Schemas["ContractType"];
export type PreviewResult = Schemas["PreviewResult"];
export type PreferencesSaved = Schemas["PreferencesSaved"];
export type SystemStatus = Schemas["SystemStatus"];
export type SourceHealth = Schemas["SourceHealth"];
