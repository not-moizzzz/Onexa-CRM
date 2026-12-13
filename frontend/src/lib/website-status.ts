// AUD-03 Phase 1: one website-status vocabulary for every discovery view.
// Must match backend/leads/discovery.py (website_status_of / website_email_section).

export type WebsiteStatus = "available" | "unavailable" | "inaccessible" | "unknown";
export type DiscoverySection = "WITH_WEBSITE_EMAIL" | "WITHOUT_WEBSITE_EMAIL" | "DISCARDED_NO_WEBSITE_EMAIL";

// Values saved by earlier versions are read, never rewritten.
const ALIASES: Record<string, WebsiteStatus> = {
  available: "available",
  accessible: "available",
  unavailable: "unavailable",
  confirmed_absent: "unavailable",
  no_website_confirmed: "unavailable",
  inaccessible: "inaccessible",
  unknown: "unknown",
  missing: "unknown", // "missing" only meant that no URL was saved
};

export const WEBSITE_STATUS_LABELS: Record<WebsiteStatus, string> = {
  available: "Website confirmed working",
  unavailable: "Confirmed: no website",
  inaccessible: "Website could not be reached",
  unknown: "Website status unknown",
};

export const NOT_ELIGIBLE_LABEL = "Not eligible";

export function normalizeWebsiteStatus(value: unknown): WebsiteStatus {
  return ALIASES[String(value ?? "").trim().toLowerCase()] ?? "unknown";
}

export function websiteStatusLabel(value: unknown): string {
  return WEBSITE_STATUS_LABELS[normalizeWebsiteStatus(value)];
}

// Section for a lead the server sent without one (older payloads). Only a
// confirmed status puts a business in an eligible section; a missing URL never
// means "without website".
export function sectionFor(lead: { website_email_section?: string | null; has_email?: boolean; website_status?: string | null }): DiscoverySection {
  const given = String(lead.website_email_section || "");
  if (given === "WITH_WEBSITE_EMAIL" || given === "WITHOUT_WEBSITE_EMAIL" || given === "DISCARDED_NO_WEBSITE_EMAIL") return given;
  if (!lead.has_email) return "DISCARDED_NO_WEBSITE_EMAIL";
  const status = normalizeWebsiteStatus(lead.website_status);
  if (status === "available") return "WITH_WEBSITE_EMAIL";
  if (status === "unavailable") return "WITHOUT_WEBSITE_EMAIL";
  return "DISCARDED_NO_WEBSITE_EMAIL";
}

// Email status words. "VALID" only means the format passed the checks; no
// mailbox was contacted, so it is never shown as "verified".
const EMAIL_STATUS_LABELS: Record<string, string> = {
  VALID: "Format valid (mailbox not verified)",
  VERIFIED: "Verified",
  INVALID: "Not usable",
  BOUNCED: "Bounced",
  UNKNOWN: "Not checked yet",
};

export function emailStatusLabel(value: unknown): string {
  const key = String(value ?? "").trim().toUpperCase();
  return EMAIL_STATUS_LABELS[key] ?? (key ? key : EMAIL_STATUS_LABELS.UNKNOWN);
}
