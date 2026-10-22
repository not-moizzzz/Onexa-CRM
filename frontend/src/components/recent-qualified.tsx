"use client";

// Recent Qualified Leads: qualified leads that have not actually been emailed
// yet, across every search (not just the current run). It reads persisted
// data from /api/leads/recent-qualified, so it survives refreshes and logins.
//
// Discarding never deletes a lead: the backend sets lead_status = DISCARDED
// and keeps an audit row. The "Discarded" view lists them with a Restore
// action, which the backend refuses when the address is suppressed.

import { useCallback, useEffect, useMemo, useState } from "react";
import { DataTable } from "./DataTable";
import type { Column } from "./DataTable";
import { LeadDrawer } from "./leads";
import { useToast } from "./toast";
import { Alert, Badge, Button, Card, Field, inputCls, Modal } from "./ui";
import { api, ApiError } from "@/lib/api";
import type { DraftStatus, Lead } from "@/lib/types";

// Fallback only: the canonical list comes from GET /api/leads/discard-reasons
// so the UI cannot drift from the backend.
const FALLBACK_REASONS = [
  "Irrelevant business",
  "Poor-quality contact",
  "Incorrect information",
  "Unsuitable outreach",
  "Other",
];

const DRAFT_LABEL: Record<DraftStatus, string> = {
  DRAFT: "Draft (incomplete)",
  AWAITING_REVIEW: "Needs attention",
  APPROVED: "Ready to send",
  SENDING: "Sending",
  SENT: "Sent",
  FAILED: "Failed",
  CANCELLED: "Cancelled",
};

function draftLabel(status: DraftStatus | null | undefined) {
  if (!status) return "No email yet";
  return DRAFT_LABEL[status] || status;
}

function websiteText(url: string | null | undefined) {
  return String(url || "").replace(/^https?:\/\//i, "").replace(/\/$/, "");
}

function websiteHref(url: string) {
  return /^https?:\/\//i.test(url) ? url : `https://${url}`;
}

/**
 * Mirrors the backend rule in outreach.generate_drafts: a draft can only be
 * written for a lead with an address that is VALID or VERIFIED.
 */
function emailUsable(lead: Lead) {
  const status = String(lead.email_status || "").toUpperCase();
  return !!String(lead.email || "").trim() && (status === "VALID" || status === "VERIFIED");
}

function emailProblem(lead: Lead) {
  if (!String(lead.email || "").trim()) return "This lead has no email address yet.";
  return "This address is not verified, so an email cannot be written for it yet.";
}

const errMsg = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

export function RecentQualifiedLeads({
  onWriteEmail,
  refreshKey = 0,
}: {
  /** Open the existing campaign workflow for this lead. */
  onWriteEmail: (lead: Lead) => void;
  /** Bump to reload (e.g. after a search or a send). */
  refreshKey?: number;
}) {
  const toast = useToast();
  const [leads, setLeads] = useState<Lead[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [detail, setDetail] = useState<Lead | null>(null);

  const [showDiscarded, setShowDiscarded] = useState(false);
  const [discarded, setDiscarded] = useState<Lead[]>([]);
  const [discardedLoading, setDiscardedLoading] = useState(false);
  const [discardedError, setDiscardedError] = useState<string | null>(null);
  const [restoringId, setRestoringId] = useState<number | null>(null);

  const [discardTarget, setDiscardTarget] = useState<Lead | null>(null);
  const [reasons, setReasons] = useState<string[]>(FALLBACK_REASONS);
  const [discardReason, setDiscardReason] = useState(FALLBACK_REASONS[0]);
  const [discardNote, setDiscardNote] = useState("");
  const [discarding, setDiscarding] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const r = await api.recentQualified();
      setLeads(r.leads);
      setError(null);
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setLoading(false);
    }
  }, []);

  const loadDiscarded = useCallback(async () => {
    setDiscardedLoading(true);
    try {
      const r = await api.discardedLeads();
      setDiscarded(r.leads);
      setDiscardedError(null);
    } catch (e) {
      setDiscardedError(errMsg(e));
    } finally {
      setDiscardedLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load, refreshKey]);

  useEffect(() => {
    let alive = true;
    api
      .discardReasons()
      .then((r) => {
        if (alive && r.reasons?.length) {
          setReasons(r.reasons);
          setDiscardReason((cur) => (r.reasons.includes(cur) ? cur : r.reasons[0]));
        }
      })
      .catch(() => {
        /* keep the fallback list */
      });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (showDiscarded) loadDiscarded();
  }, [showDiscarded, loadDiscarded, refreshKey]);

  const openDiscard = (lead: Lead) => {
    setDiscardTarget(lead);
    setDiscardReason(reasons[0]);
    setDiscardNote("");
  };

  const confirmDiscard = async () => {
    if (!discardTarget?.id) return;
    setDiscarding(true);
    try {
      await api.discardLead(discardTarget.id, { reason: discardReason, note: discardNote.trim() });
      toast.success(
        `${discardTarget.business_name || "Lead"} was discarded. It is kept in the Discarded list and can be restored.`,
        "Lead discarded",
      );
      setDiscardTarget(null);
      await load();
      if (showDiscarded) await loadDiscarded();
    } catch (e) {
      toast.error(errMsg(e), "Could not discard the lead");
    } finally {
      setDiscarding(false);
    }
  };

  const restore = async (lead: Lead) => {
    if (!lead.id) return;
    setRestoringId(lead.id);
    try {
      await api.restoreLead(lead.id);
      toast.success(`${lead.business_name || "Lead"} was restored.`, "Lead restored");
      await loadDiscarded();
      await load();
    } catch (e) {
      toast.error(errMsg(e), "Could not restore the lead");
    } finally {
      setRestoringId(null);
    }
  };

  const columns = useMemo<Column<Lead>[]>(
    () => [
      {
        key: "business_name",
        header: "Company",
        render: (l) => <span className="font-medium text-slate-900">{l.business_name || "—"}</span>,
      },
      {
        key: "website",
        header: "Website",
        render: (l) =>
          l.website ? (
            <a
              href={websiteHref(l.website)}
              target="_blank"
              rel="noreferrer"
              className="break-all text-brand-700 hover:underline"
              onClick={(e) => e.stopPropagation()}
            >
              {websiteText(l.website)}
            </a>
          ) : (
            <span className="text-slate-400">—</span>
          ),
      },
      {
        key: "lead_status",
        header: "Qualification",
        render: (l) => <Badge value={l.lead_status} />,
        value: (l) => l.lead_status || "",
      },
      {
        key: "email_status",
        header: "Email",
        render: (l) =>
          l.email ? (
            <div className="space-y-0.5">
              <span className="block break-all text-slate-700">{l.email}</span>
              <Badge value={l.email_status} />
            </div>
          ) : (
            <span className="text-slate-400">No email</span>
          ),        value: (l) => l.email || "",
      },
      {
        key: "draft_status",
        header: "Email status",
        render: (l) => (
          <Badge
            value={draftLabel(l.draft_status)}
            title={l.draft_id ? `Draft #${l.draft_id}` : "No email written yet"}
          />
        ),
        value: (l) => draftLabel(l.draft_status),
      },
      {
        key: "actions",
        header: "Actions",
        render: (l) => (
          <div className="flex flex-wrap items-center gap-1.5" onClick={(e) => e.stopPropagation()}>
            <Button variant="ghost" onClick={() => setDetail(l)} data-testid={`review-lead-${l.id}`}>
              Review
            </Button>
            <Button
              variant="secondary"
              onClick={() => onWriteEmail(l)}
              disabled={!emailUsable(l)}
              title={emailUsable(l) ? undefined : emailProblem(l)}
              data-testid={`write-email-${l.id}`}
            >
              {l.draft_id ? "Continue email" : "Write email"}
            </Button>
            <Button variant="danger" onClick={() => openDiscard(l)} data-testid={`discard-lead-${l.id}`}>
              Discard
            </Button>
          </div>
        ),
      },
    ],
    [onWriteEmail],
  );

  const discardedColumns = useMemo<Column<Lead>[]>(
    () => [
      {
        key: "business_name",
        header: "Company",
        render: (l) => <span className="font-medium text-slate-900">{l.business_name || "—"}</span>,
      },
      {
        key: "email",
        header: "Email",
        render: (l) => (l.email ? <span className="break-all">{l.email}</span> : <span className="text-slate-400">—</span>),
      },
      {
        key: "discard_reason_log",
        header: "Reason",
        render: (l) => (
          <span title={l.discard_note || undefined}>{l.discard_reason_log || l.discard_reason || "—"}</span>
        ),
        value: (l) => l.discard_reason_log || l.discard_reason || "",
      },
      {
        key: "previous_status",
        header: "Was",
        render: (l) => <Badge value={l.previous_status} />,
        value: (l) => l.previous_status || "",
      },
      {
        key: "actions",
        header: "Actions",
        render: (l) => (
          <div className="flex items-center gap-1.5" onClick={(e) => e.stopPropagation()}>
            <Button variant="ghost" onClick={() => setDetail(l)}>
              Review
            </Button>
            <Button
              variant="secondary"
              loading={restoringId === l.id}
              onClick={() => restore(l)}
              data-testid={`restore-lead-${l.id}`}
            >
              Restore
            </Button>
          </div>
        ),
      },
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [restoringId],
  );

  return (
    <>
      <Card
        title="Recent Qualified Leads"
        description="Qualified leads that have not been emailed yet, from every search. Sorted by most recently qualified."
        actions={
          <div className="flex items-center gap-2">
            <Badge value={`${leads.length} READY`} />
            <Button
              variant="ghost"
              onClick={() => setShowDiscarded((v) => !v)}
              data-testid="toggle-discarded"
            >
              {showDiscarded ? "Hide discarded" : "Discarded"}
            </Button>
          </div>
        }
      >
        {error && (
          <div className="mb-3">
            <Alert tone="error">{error}</Alert>
          </div>
        )}

        <DataTable
          testId="recent-qualified"
          columns={columns}
          rows={leads}
          rowKey={(l, i) => `${l.id ?? l.business_name}-${i}`}
          loading={loading}
          onRowClick={setDetail}
          searchable
          searchPlaceholder="Search recent qualified leads…"
          emptyMessage="No qualified leads are waiting for an email. Run a search above, or check the Discarded list."
        />

        {showDiscarded && (
          <div className="mt-6 border-t border-slate-200 pt-5">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h4 className="text-sm font-semibold text-brand-900">Discarded leads</h4>
                <p className="text-xs text-slate-500">
                  Kept for review, not deleted. Restore a lead to put it back in the qualified list.
                </p>
              </div>
              <Badge value={`${discarded.length} DISCARDED`} />
            </div>
            {discardedError && (
              <div className="mb-3">
                <Alert tone="error">{discardedError}</Alert>
              </div>
            )}
            <DataTable
              testId="discarded-leads"
              columns={discardedColumns}
              rows={discarded}
              rowKey={(l, i) => `${l.id ?? l.business_name}-${i}`}
              loading={discardedLoading}
              onRowClick={setDetail}
              searchable
              searchPlaceholder="Search discarded leads…"
              emptyMessage="No discarded leads."
            />
          </div>
        )}
      </Card>

      <Modal
        open={!!discardTarget}
        title="Discard this lead?"
        onClose={() => (discarding ? undefined : setDiscardTarget(null))}
        footer={
          <>
            <Button variant="ghost" onClick={() => setDiscardTarget(null)} disabled={discarding}>
              Cancel
            </Button>
            <Button variant="danger" loading={discarding} onClick={confirmDiscard} data-testid="confirm-discard">
              Discard lead
            </Button>
          </>
        }
      >
        <div className="space-y-4">
          <p>
            <strong>{discardTarget?.business_name || "This lead"}</strong> will be removed from the qualified and
            campaign-ready lists and cannot be emailed. It is not deleted — you can restore it later from the
            Discarded list.
          </p>

          <Field label="Reason" htmlFor="discard-reason">
            <select
              id="discard-reason"
              className={inputCls}
              value={discardReason}
              onChange={(e) => setDiscardReason(e.target.value)}
              data-testid="discard-reason"
            >
              {reasons.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
          </Field>

          <Field label="Note (optional)" htmlFor="discard-note">
            <textarea
              id="discard-note"
              className={inputCls}
              rows={3}
              value={discardNote}
              onChange={(e) => setDiscardNote(e.target.value)}
              placeholder="Anything worth remembering about this decision."
              data-testid="discard-note"
            />
          </Field>
        </div>
      </Modal>

      <LeadDrawer lead={detail} onClose={() => setDetail(null)} />
    </>
  );
}
