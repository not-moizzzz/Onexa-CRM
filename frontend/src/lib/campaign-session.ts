// Campaign setup state that must survive a page refresh (AUD-02 B7).
//
// Kept in sessionStorage: it survives a reload of this tab, is not shared with
// other tabs, and is cleared when the user leaves Campaign Setup with "Back".
// The server stays the authority: restored lead ids are re-validated and the
// campaign / job are re-read from the API.

export const CAMPAIGN_SESSION_KEY = "onexa.campaign-setup-session";

export type SearchCriteria = { keyword?: string; state?: string; county?: string };

export interface CampaignSetupSession {
  lead_ids: number[];
  search_criteria?: SearchCriteria | null;
  /** Campaign whose drafts the setup view shows. */
  campaign_id?: string | null;
  /** Campaign the next draft run adds to (retry / more recipients). */
  campaign?: { id: string; name: string } | null;
  /** Draft-generation job started by this setup session. */
  job_id?: string | null;
  phase?: "setup" | "emails";
  /** Draft list tab the user was on. */
  tab?: "DRAFT" | "AWAITING_REVIEW" | "APPROVED" | "SENDING" | "SENT" | "FAILED" | "CANCELLED";
}

function storage(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.sessionStorage;
  } catch {
    return null;
  }
}

export function readCampaignSession(): CampaignSetupSession | null {
  const raw = storage()?.getItem(CAMPAIGN_SESSION_KEY);
  if (!raw) return null;
  try {
    const value = JSON.parse(raw) as CampaignSetupSession;
    const ids = Array.isArray(value?.lead_ids)
      ? value.lead_ids.map(Number).filter((id) => Number.isInteger(id) && id > 0)
      : [];
    return ids.length ? { ...value, lead_ids: ids } : null;
  } catch {
    return null;
  }
}

/** Start a new setup session for these leads, replacing any previous one. */
export function startCampaignSession(leadIds: number[], searchCriteria?: SearchCriteria | null) {
  try {
    storage()?.setItem(CAMPAIGN_SESSION_KEY, JSON.stringify({ lead_ids: leadIds, search_criteria: searchCriteria || null }));
  } catch {
    /* storage full or disabled: the flow still works, it just won't survive a reload */
  }
}

/** Merge fields into the current session; does nothing when no session is open. */
export function updateCampaignSession(patch: Partial<Omit<CampaignSetupSession, "lead_ids">>) {
  const current = readCampaignSession();
  if (!current) return;
  try {
    storage()?.setItem(CAMPAIGN_SESSION_KEY, JSON.stringify({ ...current, ...patch }));
  } catch {
    /* see startCampaignSession */
  }
}

export function clearCampaignSession() {
  try {
    storage()?.removeItem(CAMPAIGN_SESSION_KEY);
  } catch {
    /* ignore */
  }
}
