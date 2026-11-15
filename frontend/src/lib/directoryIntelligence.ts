import type { Lead } from "./types";

/** Directory BI is available for no-URL Email and Contact leads only. */
export function canAnalyzeDirectoryLead(lead: Pick<Lead, "has_website" | "business_lead_type">): boolean {
  return !lead.has_website && (lead.business_lead_type === "EMAIL" || lead.business_lead_type === "CONTACT");
}
