import type { ApplicationStatus } from "../api/types";

/** Tracker stages in board order. */
export const STAGES: { status: ApplicationStatus; label: string }[] = [
  { status: "shortlisted", label: "Shortlisted" },
  { status: "applied", label: "Applied" },
  { status: "interviewing", label: "Interviewing" },
  { status: "offer", label: "Offer" },
  { status: "rejected", label: "Rejected" },
  { status: "withdrawn", label: "Withdrawn" },
];
