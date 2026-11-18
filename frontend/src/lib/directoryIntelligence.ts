import type { Lead } from "./types";

/** Directory BI is separate from email verification and drafting eligibility. */
export function canAnalyzeDirectoryLead(lead: Pick<Lead, "has_website">): boolean {
  return !lead.has_website;
}
