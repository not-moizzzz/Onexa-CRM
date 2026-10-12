"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { DataTable } from "@/components/DataTable";
import { accountLabel, ContactBadge, DraftEditor, FitBadge } from "@/components/drafts";
import { leadColumns } from "@/components/leads";
import { JobPanel, StatsRow } from "@/components/shell";
import { Alert, Badge, Button, Card, cx, Field, inputCls, Metric, Modal, PageHeader, Toggle } from "@/components/ui";
import { useAppState, useJob } from "@/lib/app-state";
import { api, ApiError } from "@/lib/api";
import type { Draft, DraftSendResult, DraftSendRow, DraftStatus, GenerateResult, Lead, Proposal, RecipientType, SenderAccount } from "@/lib/types";

const TABS: { key: DraftStatus; label: string }[] = [
  { key: "AWAITING_REVIEW", label: "To review" },
  { key: "APPROVED", label: "Approved" },
  { key: "SENT", label: "Sent" },
  { key: "FAILED", label: "Failed" },
  { key: "CANCELLED", label: "Cancelled" },
];
const OPEN_STATES: DraftStatus[] = ["DRAFT", "AWAITING_REVIEW", "APPROVED", "SENDING"];
const MAX_GENERATE = 50;

const errMsg = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

export default function CampaignView() {
  const { dryRun, setDryRun, config, refreshStats, bumpData, dataVersion, jobIds, setJobId } = useAppState();
  const maxRun = config?.max_emails_per_run ?? 10;

  // Reference data
  const [accounts, setAccounts] = useState<SenderAccount[]>([]);
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [recipientTypes, setRecipientTypes] = useState<RecipientType[]>([]);
  const [refError, setRefError] = useState<string | null>(null);

  // Step 1: eligible leads -> drafts
  const [sendable, setSendable] = useState<Lead[]>([]);
  const [leadsLoading, setLeadsLoading] = useState(true);
  const [leadsError, setLeadsError] = useState<string | null>(null);
  const [selectedLeads, setSelectedLeads] = useState<Set<string | number>>(new Set());
  const [genAccount, setGenAccount] = useState<number | "">("");
  const [genType, setGenType] = useState("auto");
  const [genError, setGenError] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);

  // Step 2: drafts
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [draftsLoading, setDraftsLoading] = useState(true);
  const [draftsError, setDraftsError] = useState<string | null>(null);
  const [tab, setTab] = useState<DraftStatus>("AWAITING_REVIEW");
  const [editorId, setEditorId] = useState<number | null>(null);

  // Step 3: send approved
  const [selectedApproved, setSelectedApproved] = useState<Set<string | number>>(new Set());
  const [confirmIds, setConfirmIds] = useState<number[] | null>(null);
  const [sendError, setSendError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [openRow, setOpenRow] = useState<DraftSendRow | null>(null);

  const loadRefs = useCallback(async () => {
    try {
      const [a, p, t] = await Promise.all([api.accounts(), api.proposals(), api.recipientTypes()]);
      setAccounts(a.accounts);
      setProposals(p.proposals);
      setRecipientTypes(t.types);
      setGenAccount((prev) => (prev === "" && a.default_id ? a.default_id : prev));
      setRefError(null);
    } catch (e) {
      setRefError(errMsg(e));
    }
  }, []);

  const loadSendable = useCallback(async () => {
    setLeadsLoading(true);
    try {
      setSendable((await api.sendableLeads()).leads);
      setLeadsError(null);
    } catch (e) {
      setLeadsError(errMsg(e));
    } finally {
      setLeadsLoading(false);
    }
  }, []);

  const loadDrafts = useCallback(async () => {
    setDraftsLoading(true);
    try {
      setDrafts((await api.drafts()).drafts);
      setDraftsError(null);
    } catch (e) {
      setDraftsError(errMsg(e));
    } finally {
      setDraftsLoading(false);
    }
  }, []);

  const reloadAll = useCallback(() => {
    loadSendable();
    loadDrafts();
    loadRefs();
  }, [loadSendable, loadDrafts, loadRefs]);

  useEffect(() => {
    reloadAll();
  }, [reloadAll, dataVersion]);

  const genJob = useJob<GenerateResult>(
    jobIds.drafts,
    () => {
      setSelectedLeads(new Set());
      setTab("AWAITING_REVIEW");
      reloadAll();
    },
    () => setJobId("drafts", undefined),
  );
  const sendJob = useJob<DraftSendResult>(
    jobIds.send,
    () => {
      setSelectedApproved(new Set());
      refreshStats();
      bumpData();
    },
    () => setJobId("send", undefined),
  );

  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const d of drafts) c[d.status] = (c[d.status] || 0) + 1;
    return c;
  }, [drafts]);
  const openDraftByLead = useMemo(() => {
    const m = new Map<number, Draft>();
    for (const d of drafts) if (OPEN_STATES.includes(d.status)) m.set(d.lead_id, d);
    return m;
  }, [drafts]);
  const tabRows = useMemo(
    () => drafts.filter((d) => (tab === "AWAITING_REVIEW" ? d.status === "AWAITING_REVIEW" || d.status === "DRAFT" : d.status === tab)),
    [drafts, tab],
  );
  const approved = useMemo(() => drafts.filter((d) => d.status === "APPROVED"), [drafts]);
  const approvedSelected = approved.filter((d) => selectedApproved.has(d.id));
  const accountById = useMemo(() => new Map(accounts.map((a) => [a.id, a])), [accounts]);

  // ------------------------------------------------------------
  const generate = async () => {
    setGenError(null);
    const ids = sendable.filter((l) => l.id != null && selectedLeads.has(l.id)).map((l) => l.id as number);
    if (!ids.length) return;
    if (ids.length > MAX_GENERATE) {
      setGenError(`Select at most ${MAX_GENERATE} leads at a time.`);
      return;
    }
    setGenerating(true);
    try {
      const j = await api.generateDrafts({
        lead_ids: ids,
        sender_account_id: genAccount === "" ? null : genAccount,
        recipient_type: genType,
      });
      setJobId("drafts", j.id);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && e.activeJob) {
        setGenError(`Another operation (${e.activeJob.type}) is already running. Wait for it to finish.`);
      } else {
        setGenError(errMsg(e));
      }
    } finally {
      setGenerating(false);
    }
  };

  const startSend = async (ids: number[]) => {
    setSendError(null);
    setStarting(true);
    try {
      const j = await api.sendDrafts({ draft_ids: ids, dry_run: dryRun, confirm_live_send: !dryRun });
      setJobId("send", j.id);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && e.activeJob) {
        setSendError(`Another operation (${e.activeJob.type}) is already running. Wait for it to finish.`);
      } else {
        setSendError(errMsg(e));
      }
    } finally {
      setStarting(false);
    }
  };

  const confirmDrafts = (confirmIds || []).map((id) => drafts.find((d) => d.id === id)).filter(Boolean) as Draft[];
  const genResult = genJob.job?.status === "succeeded" ? genJob.job.result : null;
  const sendResult = sendJob.job?.status === "succeeded" ? sendJob.job.result : null;

  return (
    <>
      <PageHeader
        title="Review & Send"
        description="1) Pick leads and generate drafts. 2) Review, edit and approve each email. 3) Send only the approved emails. Nothing is sent without your approval."
        actions={
          <Link href="/settings" className="text-sm font-medium text-brand-700 hover:underline">
            Sending accounts & settings →
          </Link>
        }
      />
      <StatsRow />
      {refError && (
        <div className="mt-4">
          <Alert tone="error">{refError}</Alert>
        </div>
      )}

      <div className="mt-6 grid gap-6 xl:grid-cols-[360px_1fr]">
        {/* ---------------- Left: actions ---------------- */}
        <div className="space-y-6">
          <Card title="1. Generate drafts" description="Creates one draft per selected lead for you to review. No email is sent.">
            <div className="space-y-4">
              <Field label="Send from" htmlFor="gen-account" hint="You can change it per email while reviewing.">
                <select id="gen-account" className={inputCls} value={genAccount} onChange={(e) => setGenAccount(e.target.value ? Number(e.target.value) : "")}>
                  <option value="">Default account</option>
                  {accounts.map((a) => (
                    <option key={a.id} value={a.id} disabled={!a.is_active}>
                      {accountLabel(a)}
                      {a.is_default ? " — default" : ""}
                      {!a.is_active ? " (off)" : ""}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Recipient type" htmlFor="gen-type" hint="Auto uses evidence from the address/job title, otherwise your default from Settings.">
                <select id="gen-type" className={inputCls} value={genType} onChange={(e) => setGenType(e.target.value)}>
                  <option value="auto">Auto (per lead)</option>
                  {recipientTypes.map((t) => (
                    <option key={t.key} value={t.key}>
                      {t.label}
                    </option>
                  ))}
                </select>
              </Field>
              <Button className="w-full" onClick={generate} loading={generating || genJob.running} disabled={selectedLeads.size === 0} data-testid="generate-drafts">
                ✎ Generate {selectedLeads.size || ""} draft{selectedLeads.size === 1 ? "" : "s"}
              </Button>
              {selectedLeads.size === 0 && <p className="text-xs text-slate-500">Tick leads in the Eligible leads table below.</p>}
              {genError && <Alert tone="error">{genError}</Alert>}
              {genResult && (
                <Alert tone={genResult.created_count ? "success" : "warning"} title={`${genResult.created_count} draft(s) created`}>
                  {genResult.skipped.length > 0 && (
                    <details>
                      <summary className="cursor-pointer">{genResult.skipped.length} skipped</summary>
                      <ul className="mt-1 list-disc pl-4">
                        {genResult.skipped.map((s) => (
                          <li key={s.lead_id}>
                            {s.business || `Lead ${s.lead_id}`}: {s.reason}
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                </Alert>
              )}
            </div>
          </Card>

          <Card title="3. Send approved emails" description={`Tick approved emails in the Approved tab. Max ${maxRun} per run.`}>
            <div className="space-y-4">
              <Toggle id="dry-run" checked={dryRun} onChange={setDryRun} label="Dry Run" />
              <p className={cx("rounded-lg px-3 py-2 text-xs", dryRun ? "bg-brand-50 text-brand-800" : "bg-cube-red-light text-[#7f1d1d]")}>
                {dryRun
                  ? "Dry Run: nothing is sent; the emails are only logged in history and stay approved."
                  : "LIVE: real emails are sent through the selected sending account(s). You will be asked to confirm."}
              </p>
              <Button
                className="w-full"
                variant={dryRun ? "primary" : "danger"}
                disabled={approvedSelected.length === 0 || approvedSelected.length > maxRun}
                loading={starting || sendJob.running}
                onClick={() => setConfirmIds(approvedSelected.map((d) => d.id))}
                data-testid="send-button"
              >
                📧 {dryRun ? "DRY RUN" : "SEND"} {approvedSelected.length} APPROVED EMAIL{approvedSelected.length === 1 ? "" : "S"}
              </Button>
              {approvedSelected.length > maxRun && <Alert tone="warning">Select at most {maxRun} emails per run.</Alert>}
              {approved.length > 0 && approvedSelected.length === 0 && (
                <button className="text-xs font-medium text-brand-700 underline" onClick={() => {
                  setTab("APPROVED");
                  setSelectedApproved(new Set(approved.slice(0, maxRun).map((d) => d.id)));
                }}>
                  Select the first {Math.min(maxRun, approved.length)} approved email(s)
                </button>
              )}
              {sendError && <Alert tone="error">{sendError}</Alert>}
            </div>
          </Card>

          <Card title="Sending accounts" description="Limits and status for today.">
            {accounts.length === 0 ? (
              <p className="text-sm text-slate-500">
                No sending account yet. <Link href="/settings" className="text-brand-700 underline">Add one in Settings</Link>.
              </p>
            ) : (
              <ul className="space-y-3 text-sm">
                {accounts.map((a) => (
                  <li key={a.id} className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <p className="truncate font-medium text-slate-800">{a.label}</p>
                      <p className="truncate text-xs text-slate-500">{a.from_email}</p>
                      <p className="text-xs text-slate-500">
                        {a.sent_today}/{a.effective_daily_limit} today{a.warmup_enabled ? " · warm-up" : ""}
                      </p>
                    </div>
                    <div className="flex shrink-0 flex-col items-end gap-1">
                      <Badge value={a.status} title={a.blocked_reason || undefined} />
                      <Badge value={a.account_age === "new" ? "NEW ACCOUNT" : "EXISTING ACCOUNT"} />
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>

        {/* ---------------- Right: drafts + leads ---------------- */}
        <div className="min-w-0 space-y-6">
          <JobPanel job={genJob.job} error={genJob.error} title="Generating drafts" />
          <JobPanel job={sendJob.job} error={sendJob.error} title={sendJob.job?.params?.dry_run === false ? "Live send" : "Dry run"} />
          {sendResult && <SendResultCard result={sendResult} onOpen={setOpenRow} />}

          <Card
            title="2. Review drafts"
            description="Click an email to read, edit, regenerate, approve or cancel it."
            actions={
              <Button variant="secondary" onClick={loadDrafts} loading={draftsLoading}>
                Refresh
              </Button>
            }
          >
            <div className="mb-4 flex flex-wrap gap-1 border-b border-slate-200" role="tablist">
              {TABS.map((t) => {
                const n = t.key === "AWAITING_REVIEW" ? (counts.AWAITING_REVIEW || 0) + (counts.DRAFT || 0) : counts[t.key] || 0;
                return (
                  <button
                    key={t.key}
                    role="tab"
                    aria-selected={tab === t.key}
                    onClick={() => setTab(t.key)}
                    className={cx(
                      "-mb-px border-b-2 px-3 py-2 text-sm font-medium",
                      tab === t.key ? "border-brand-600 text-brand-700" : "border-transparent text-slate-500 hover:text-slate-700",
                    )}
                  >
                    {t.label} <span className="ml-1 rounded bg-slate-100 px-1.5 text-xs text-slate-600">{n}</span>
                  </button>
                );
              })}
            </div>
            <DataTable<Draft>
              testId="drafts-table"
              rows={tabRows}
              rowKey={(d) => d.id}
              loading={draftsLoading}
              error={draftsError}
              onRowClick={(d) => setEditorId(d.id)}
              selectable={tab === "APPROVED"}
              selected={selectedApproved}
              onSelectedChange={setSelectedApproved}
              emptyMessage={
                tab === "AWAITING_REVIEW"
                  ? "Nothing to review. Generate drafts from the eligible leads below."
                  : tab === "APPROVED"
                    ? "No approved emails yet. Open a draft and click Approve."
                    : "Nothing here."
              }
              columns={[
                {
                  key: "recipient_email",
                  header: "To",
                  render: (d) => (
                    <div className="min-w-0">
                      <p className="font-medium text-slate-900">{d.business_name}</p>
                      <p className="break-all text-xs text-slate-500">{d.recipient_email}</p>
                    </div>
                  ),
                },
                { key: "recipient_type_label", header: "Recipient type" },
                { key: "proposal_category", header: "Service", render: (d) => d.proposal_category || <span className="text-slate-400">—</span> },
                { key: "subject", header: "Subject", render: (d) => <span className="line-clamp-2">{d.subject}</span> },
                { key: "contact_state", header: "Contact", render: (d) => <ContactBadge state={d.contact_state} /> },
                { key: "fit", header: "Fit", value: (d) => d.context?.prospect_fit, render: (d) => <FitBadge fit={d.context?.prospect_fit} /> },
                {
                  key: "sender_account_id",
                  header: "From",
                  value: (d) => accountById.get(d.sender_account_id ?? -1)?.from_email || "",
                  render: (d) => <span className="text-xs">{accountById.get(d.sender_account_id ?? -1)?.from_email || <span className="text-rose-600">not set</span>}</span>,
                },
                { key: "status", header: "Status", render: (d) => <Badge value={d.status} title={d.error || undefined} /> },
              ]}
            />
          </Card>

          <Card
            title={`Eligible leads (${sendable.length})`}
            description="QUALIFIED/READY leads with a VALID/VERIFIED email that were never emailed. Tick the ones to draft emails for."
            actions={
              <Button variant="secondary" onClick={loadSendable} loading={leadsLoading}>
                Refresh
              </Button>
            }
          >
            <DataTable
              testId="sendable-table"
              selectable
              selected={selectedLeads}
              onSelectedChange={setSelectedLeads}
              columns={leadColumns({
                primary: ["business_name", "email", "recipient_type", "proposal_category", "prospect_fit", "lead_score", "city", "state"],
                extra: [
                  {
                    key: "_draft",
                    header: "Draft",
                    value: (l) => openDraftByLead.get(l.id as number)?.status || "",
                    render: (l) => {
                      const d = openDraftByLead.get(l.id as number);
                      return d ? (
                        <button className="text-xs text-brand-700 underline" onClick={(e) => { e.stopPropagation(); setEditorId(d.id); }}>
                          {d.status.replace("_", " ").toLowerCase()}
                        </button>
                      ) : (
                        <span className="text-slate-400">—</span>
                      );
                    },
                  },
                ],
              })}
              rows={sendable}
              rowKey={(l, i) => l.id ?? i}
              loading={leadsLoading}
              error={leadsError}
              emptyMessage={
                <>
                  No eligible leads. Leads need a QUALIFIED status and a VALID email —{" "}
                  <Link href="/qualify" className="text-brand-700 underline">
                    run QUALIFY LEADS
                  </Link>
                  .
                </>
              }
            />
          </Card>
        </div>
      </div>

      <DraftEditor
        draftId={editorId}
        onClose={() => setEditorId(null)}
        onChanged={loadDrafts}
        onSendNow={(d) => {
          setEditorId(null);
          setConfirmIds([d.id]);
        }}
        accounts={accounts}
        proposals={proposals}
        recipientTypes={recipientTypes}
      />

      <Modal
        open={confirmIds !== null}
        title={dryRun ? "Dry run these emails?" : "Send real emails?"}
        onClose={() => setConfirmIds(null)}
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmIds(null)}>
              Cancel
            </Button>
            <Button
              variant={dryRun ? "primary" : "danger"}
              data-testid="confirm-live-send"
              disabled={confirmDrafts.length === 0}
              onClick={() => {
                const ids = confirmDrafts.map((d) => d.id);
                setConfirmIds(null);
                startSend(ids);
              }}
            >
              {dryRun ? "Dry run" : "Send"} {confirmDrafts.length} email{confirmDrafts.length === 1 ? "" : "s"}
            </Button>
          </>
        }
      >
        <p>
          {dryRun ? (
            <>Dry Run is <strong>on</strong>: nothing will be sent. The emails are logged only.</>
          ) : (
            <>Dry Run is <strong>off</strong>. These approved emails will be sent for real:</>
          )}
        </p>
        <ul className="mt-2 max-h-72 divide-y divide-slate-100 overflow-auto rounded-lg border border-slate-200" data-testid="confirm-send-list">
          {confirmDrafts.map((d) => (
            <li key={d.id} className="flex items-center justify-between gap-3 px-3 py-2">
              <span className="min-w-0 break-words">
                {d.business_name} — <span className="text-slate-500">{d.recipient_email}</span>
                <span className="block text-xs text-slate-500">
                  “{d.subject}” · from {accountById.get(d.sender_account_id ?? -1)?.from_email || "?"}
                </span>
              </span>
              <Button
                variant="secondary"
                className="shrink-0"
                onClick={() => {
                  setConfirmIds((ids) => (ids || []).filter((x) => x !== d.id));
                  setSelectedApproved((s) => {
                    const n = new Set(s);
                    n.delete(d.id);
                    return n;
                  });
                }}
                aria-label={`Don't send to ${d.business_name}`}
              >
                🗑 Remove
              </Button>
            </li>
          ))}
        </ul>
        {confirmDrafts.length === 0 && <p className="mt-2 text-amber-700">All emails removed. Nothing will be sent.</p>}
      </Modal>

      <Modal open={!!openRow} title={openRow?.subject || "Email"} onClose={() => setOpenRow(null)}>
        <p className="mb-2 text-xs text-slate-500">
          To: {openRow?.email} · <Badge value={openRow?.status} />
        </p>
        <pre className="max-h-[60vh] overflow-auto whitespace-pre-wrap font-sans">{openRow?.body}</pre>
      </Modal>
    </>
  );
}

function SendResultCard({ result, onOpen }: { result: DraftSendResult; onOpen: (r: DraftSendRow) => void }) {
  return (
    <Card title={result.campaign_id ? `${result.dry_run ? "Dry run" : "Campaign"}: ${result.campaign_id}` : "Send result"}>
      <div className="space-y-4" data-testid="send-result">
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Metric label="Sent" value={result.summary.sent} tone="good" />
          <Metric label="Dry run" value={result.summary.dry_run} />
          <Metric label="Failed" value={result.summary.failed} tone={result.summary.failed ? "bad" : "default"} />
          <Metric label="Skipped" value={result.summary.skipped} tone={result.summary.skipped ? "warn" : "default"} />
        </div>
        {result.skipped.length > 0 && (
          <Alert tone="warning" title="Skipped (nothing was sent to these)">
            <ul className="list-disc pl-4">
              {result.skipped.map((s) => (
                <li key={s.draft_id}>
                  {s.business || `Draft ${s.draft_id}`} {s.email && `(${s.email})`}: {s.reason}
                </li>
              ))}
            </ul>
          </Alert>
        )}
        {result.results.length > 0 && (
          <>
            <DataTable<DraftSendRow>
              testId="send-results-table"
              columns={[
                { key: "business", header: "Business" },
                { key: "email", header: "Email" },
                { key: "subject", header: "Subject" },
                { key: "status", header: "Status", render: (r) => <Badge value={r.status} title={r.status} /> },
              ]}
              rows={result.results}
              rowKey={(r, i) => `${r.draft_id}-${i}`}
              onRowClick={(r) => r.body && onOpen(r)}
              searchable={false}
            />
            <p className="text-xs text-slate-500">Click a row to read the email exactly as sent.</p>
          </>
        )}
      </div>
    </Card>
  );
}

