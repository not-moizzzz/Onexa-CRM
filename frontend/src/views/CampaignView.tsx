"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { DataTable } from "@/components/DataTable";
import {
  accountLabel,
  ContactBadge,
  DraftEditor,
  FitBadge,
  SendConfirmModal,
  SendResultCard,
  StatusBadge,
  TONES,
  useDraftSender,
} from "@/components/drafts";
import { leadColumns } from "@/components/leads";
import { JobPanel } from "@/components/shell";
import { Alert, Badge, Button, Card, cx, Field, inputCls, PageHeader, Toggle } from "@/components/ui";
import { useAppState, useJob } from "@/lib/app-state";
import { api, ApiError } from "@/lib/api";
import { useToast } from "@/components/toast";
import type { CampaignSummary, Draft, DraftStatus, GenerateResult, Lead, Proposal, RecipientType, SenderAccount } from "@/lib/types";

const TABS: { key: DraftStatus; label: string; hint: string }[] = [
  { key: "APPROVED", label: "Ready to send", hint: "Passed every check. Tick the ones to send, or open one to read or edit it." },
  { key: "AWAITING_REVIEW", label: "Needs attention", hint: "These need a look first (AI failed, possible competitor, a claim to reword…)." },
  { key: "SENT", label: "Sent", hint: "Accepted by the mail server." },
  { key: "FAILED", label: "Failed", hint: "Not sent. Open one to see why; reopen it to try again." },
  { key: "CANCELLED", label: "Cancelled", hint: "You chose not to send these." },
];
const OPEN_STATES: DraftStatus[] = ["DRAFT", "AWAITING_REVIEW", "APPROVED", "SENDING"];
const MAX_GENERATE = 100;

const errMsg = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

export default function CampaignView() {
  const { dryRun, setDryRun, config, jobIds, setJobId, dataVersion } = useAppState();
  const toast = useToast();
  const maxRun = config?.max_emails_per_run ?? 100;

  // Reference data
  const [accounts, setAccounts] = useState<SenderAccount[]>([]);
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [recipientTypes, setRecipientTypes] = useState<RecipientType[]>([]);
  const [campaigns, setCampaigns] = useState<CampaignSummary[]>([]);
  const [refError, setRefError] = useState<string | null>(null);

  // Step 1: eligible leads -> campaign drafts
  const [sendable, setSendable] = useState<Lead[]>([]);
  const [leadsLoading, setLeadsLoading] = useState(true);
  const [leadsError, setLeadsError] = useState<string | null>(null);
  const [selectedLeads, setSelectedLeads] = useState<Set<string | number>>(new Set());
  const [campaignName, setCampaignName] = useState("");
  const [genProposal, setGenProposal] = useState("auto");
  const [genTone, setGenTone] = useState("");
  const [genAccount, setGenAccount] = useState<number | "">("");
  const [genType, setGenType] = useState("auto");
  const [genError, setGenError] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);

  // Step 2: drafts
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [draftsLoading, setDraftsLoading] = useState(true);
  const [draftsError, setDraftsError] = useState<string | null>(null);
  const [campaignFilter, setCampaignFilter] = useState("");
  const [tab, setTab] = useState<DraftStatus>("APPROVED");
  const [editorId, setEditorId] = useState<number | null>(null);
  const [bulkMsg, setBulkMsg] = useState<{ tone: "success" | "warning"; text: string } | null>(null);
  const [approving, setApproving] = useState(false);
  const [campaignBusy, setCampaignBusy] = useState(false);
  const [campaignMsg, setCampaignMsg] = useState<string | null>(null);

  // Step 3: send
  const [selectedReady, setSelectedReady] = useState<Set<string | number>>(new Set());
  const [confirmIds, setConfirmIds] = useState<number[] | null>(null);

  const loadRefs = useCallback(async () => {
    try {
      const [a, p, t, h] = await Promise.all([api.accounts(), api.proposals(), api.recipientTypes(), api.history()]);
      setAccounts(a.accounts);
      setProposals(p.proposals);
      setRecipientTypes(t.types);
      setCampaigns(h.campaigns.filter((c) => c.kind === "bulk" || c.kind === "website" || c.kind === "manual"));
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
      setDrafts((await api.drafts(undefined, campaignFilter || undefined)).drafts);
      setDraftsError(null);
    } catch (e) {
      setDraftsError(errMsg(e));
    } finally {
      setDraftsLoading(false);
    }
  }, [campaignFilter]);

  const reloadAll = useCallback(() => {
    loadSendable();
    loadDrafts();
    loadRefs();
  }, [loadSendable, loadDrafts, loadRefs]);

  const selectedCampaign = useMemo(
    () => campaigns.find((c) => c.campaign_id === campaignFilter),
    [campaigns, campaignFilter],
  );

  const toggleCampaignPause = async () => {
    if (!selectedCampaign) return;
    setCampaignBusy(true);
    setCampaignMsg(null);
    try {
      if (selectedCampaign.paused) await api.resumeCampaign(selectedCampaign.campaign_id);
      else await api.pauseCampaign(selectedCampaign.campaign_id, "Paused by user.");
      await loadRefs();
    } catch (e) {
      setCampaignMsg(errMsg(e));
    } finally {
      setCampaignBusy(false);
    }
  };

  useEffect(() => {
    reloadAll();
  }, [reloadAll, dataVersion]);

  useEffect(() => setSelectedReady(new Set()), [campaignFilter, tab]);

  const genJob = useJob<GenerateResult>(
    jobIds.drafts,
    (j) => {
      setSelectedLeads(new Set());
      setCampaignName("");
      if (j.result?.campaign_id) setCampaignFilter(j.result.campaign_id);
      setTab(j.result && j.result.ready_count === 0 && j.result.created_count > 0 ? "AWAITING_REVIEW" : "APPROVED");
      reloadAll();
      const created = j.result?.created_count ?? 0;
      const readyCount = j.result?.ready_count ?? 0;
      toast.success(
        `${created} email${created === 1 ? "" : "s"} written · ${readyCount} ready to send.`,
        "Drafts generated",
      );
    },
    () => setJobId("drafts", undefined),
  );
  const sender = useDraftSender(() => setSelectedReady(new Set()));

  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const d of drafts) {
      const k = d.status === "DRAFT" ? "AWAITING_REVIEW" : d.status;
      c[k] = (c[k] || 0) + 1;
    }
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
  const ready = useMemo(() => drafts.filter((d) => d.status === "APPROVED"), [drafts]);
  const readySelected = ready.filter((d) => selectedReady.has(d.id));
  const accountById = useMemo(() => new Map(accounts.map((a) => [a.id, a])), [accounts]);
  const campaignById = useMemo(() => new Map(campaigns.map((c) => [c.campaign_id, c])), [campaigns]);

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
        proposal_id: genProposal,
        campaign_name: campaignName.trim(),
        tone: genTone,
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

  const markAllReady = async () => {
    const ids = tabRows.map((d) => d.id);
    if (!ids.length) return;
    setApproving(true);
    setBulkMsg(null);
    try {
      const r = await api.approveMany(ids);
      setBulkMsg(
        r.failed.length
          ? { tone: "warning", text: `${r.approved.length} marked ready. ${r.failed.length} can’t be sent yet: ${r.failed.map((f) => f.reason).join(" · ")}` }
          : { tone: "success", text: `${r.approved.length} email(s) marked ready to send.` },
      );
      loadDrafts();
    } catch (e) {
      setBulkMsg({ tone: "warning", text: errMsg(e) });
    } finally {
      setApproving(false);
    }
  };

  const confirmDrafts = (confirmIds || []).map((id) => drafts.find((d) => d.id === id)).filter(Boolean) as Draft[];
  const genResult = genJob.job?.status === "succeeded" ? genJob.job.result : null;
  const currentTab = TABS.find((t) => t.key === tab)!;

  return (
    <>
      <PageHeader
        title="Campaigns"
        description="1) Pick leads, choose the proposal once and create a campaign. 2) Emails that pass every check are ready to send; fix the ones that need attention. 3) Confirm and send."
        actions={
          <Link href="/settings" className="text-sm font-medium text-brand-700 hover:underline">
            Sending accounts & settings →
          </Link>
        }
      />
      {refError && (
        <div className="mb-4">
          <Alert tone="error">{refError}</Alert>
        </div>
      )}

      <div className="grid gap-6 xl:grid-cols-[360px_1fr]">
        {/* ---------------- Left: actions ---------------- */}
        <div className="space-y-6">
          <Card title="1. Create a campaign" description="Writes one email per selected lead. Nothing is sent.">
            <div className="space-y-4">
              <Field label="Campaign name (optional)" htmlFor="gen-name" hint="Shown in Campaign History.">
                <input id="gen-name" className={inputCls} value={campaignName} maxLength={120} placeholder="e.g. Deck builders – Georgia" onChange={(e) => setCampaignName(e.target.value)} />
              </Field>
              <Field label="Proposal for the whole campaign" htmlFor="gen-proposal" hint="Chosen once for every email in this campaign.">
                <select id="gen-proposal" className={inputCls} value={genProposal} onChange={(e) => setGenProposal(e.target.value)}>
                  <option value="auto">Best match for each lead (picked during qualification)</option>
                  {proposals.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.id}. {p.category}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Tone" htmlFor="gen-tone">
                <select id="gen-tone" className={inputCls} value={genTone} onChange={(e) => setGenTone(e.target.value)}>
                  {TONES.map((t) => (
                    <option key={t.key} value={t.key}>
                      {t.label}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Send from" htmlFor="gen-account">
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
              <details className="text-sm">
                <summary className="cursor-pointer text-xs font-medium text-slate-600">More options</summary>
                <div className="mt-2">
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
                </div>
              </details>
              <Button className="w-full" onClick={generate} loading={generating || genJob.running} disabled={selectedLeads.size === 0} data-testid="generate-drafts">
                ✎ Write {selectedLeads.size || ""} email{selectedLeads.size === 1 ? "" : "s"}
              </Button>
              {selectedLeads.size === 0 && <p className="text-xs text-slate-500">Tick leads in the Eligible leads table below.</p>}
              {genError && <Alert tone="error">{genError}</Alert>}
              {genResult && (
                <Alert tone={genResult.created_count ? "success" : "warning"} title={`${genResult.created_count} email(s) written${genResult.campaign_name ? ` in “${genResult.campaign_name}”` : ""}`}>
                  {genResult.created_count > 0 && (
                    <p>
                      {genResult.ready_count} ready to send · {genResult.needs_attention_count} need attention
                    </p>
                  )}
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

          <Card title="3. Send" description={`Tick emails in “Ready to send”. At most ${maxRun} per run.`}>
            <div className="space-y-4">
              <Toggle id="dry-run" checked={dryRun} onChange={setDryRun} label="Dry Run (practice, nothing is sent)" />
              <p className={cx("rounded-lg px-3 py-2 text-xs", dryRun ? "bg-brand-50 text-brand-800" : "bg-cube-red-light text-[#7f1d1d]")}>
                {dryRun
                  ? "Dry Run: nothing is sent; the emails are only logged in history and stay ready."
                  : "LIVE: real emails are sent. You will see every recipient and email before confirming."}
              </p>
              <Button
                className="w-full"
                variant={dryRun ? "primary" : "danger"}
                disabled={readySelected.length === 0 || readySelected.length > maxRun}
                loading={sender.starting || sender.job.running}
                onClick={() => setConfirmIds(readySelected.map((d) => d.id))}
                data-testid="send-button"
              >
                📧 {dryRun ? "Dry run" : "Send"} {readySelected.length} email{readySelected.length === 1 ? "" : "s"}…
              </Button>
              {readySelected.length > maxRun && <Alert tone="warning">Select at most {maxRun} emails per run.</Alert>}
              {ready.length > 0 && readySelected.length === 0 && (
                <button
                  className="text-xs font-medium text-brand-700 underline"
                  onClick={() => {
                    setTab("APPROVED");
                    setSelectedReady(new Set(ready.slice(0, maxRun).map((d) => d.id)));
                  }}
                >
                  Select the first {Math.min(maxRun, ready.length)} ready email(s)
                </button>
              )}
              {sender.error && <Alert tone="error">{sender.error}</Alert>}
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
                    <Badge value={a.status} title={a.blocked_reason || undefined} />
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>

        {/* ---------------- Right: emails + leads ---------------- */}
        <div className="min-w-0 space-y-6">
          <JobPanel job={genJob.job} error={genJob.error} title="Writing emails" />
          <JobPanel job={sender.job.job} error={sender.job.error} title={sender.job.job?.params?.dry_run === false ? "Sending" : "Dry run"} />
          {sender.result && <SendResultCard result={sender.result} />}

          <Card
            title="2. Emails"
            description={currentTab.hint}
            actions={
              <>
                  <select aria-label="Campaign" className={cx(inputCls, "w-64")} value={campaignFilter} onChange={(e) => setCampaignFilter(e.target.value)}>
                    <option value="">All campaigns</option>
                    {campaigns.map((c) => (
                      <option key={c.campaign_id} value={c.campaign_id}>
                        {c.name || c.campaign_id}
                        {c.paused ? " (paused)" : ""}
                      </option>
                    ))}
                  </select>
                  {selectedCampaign && (
                    <Button variant="secondary" loading={campaignBusy} onClick={toggleCampaignPause}>
                      {selectedCampaign.paused ? "Resume campaign" : "Pause campaign"}
                    </Button>
                  )}
                  <Button variant="secondary" onClick={loadDrafts} loading={draftsLoading}>
                    Refresh
                  </Button>
                </>
              }
            >
              {selectedCampaign?.paused && (
                <div className="mb-4">
                  <Alert tone="warning" title="This campaign is paused">
                    {selectedCampaign.pause_reason || "No emails in this campaign will be sent until you resume it."}
                  </Alert>
                </div>
              )}
              {campaignMsg && (
                <div className="mb-4">
                  <Alert tone="error" onClose={() => setCampaignMsg(null)}>
                    {campaignMsg}
                  </Alert>
                </div>
              )}
            <div className="mb-4 flex flex-wrap gap-1 border-b border-slate-200" role="tablist">
              {TABS.map((t) => (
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
                  {t.label} <span className="ml-1 rounded bg-slate-100 px-1.5 text-xs text-slate-600">{counts[t.key] || 0}</span>
                </button>
              ))}
            </div>
            {tab === "AWAITING_REVIEW" && tabRows.length > 0 && (
              <div className="mb-4 flex flex-wrap items-center gap-3">
                <Button variant="success" onClick={markAllReady} loading={approving}>
                  ✓ Mark all {tabRows.length} ready to send
                </Button>
                <span className="text-xs text-slate-500">Only after you have read them. Emails with a blocking problem stay here.</span>
              </div>
            )}
            {bulkMsg && (
              <div className="mb-4">
                <Alert tone={bulkMsg.tone} onClose={() => setBulkMsg(null)}>
                  {bulkMsg.text}
                </Alert>
              </div>
            )}
            <DataTable<Draft>
              testId="drafts-table"
              rows={tabRows}
              rowKey={(d) => d.id}
              loading={draftsLoading}
              error={draftsError}
              onRowClick={(d) => setEditorId(d.id)}
              selectable={tab === "APPROVED"}
              selected={selectedReady}
              onSelectedChange={setSelectedReady}
              emptyMessage={
                tab === "APPROVED"
                  ? "No emails ready to send. Create a campaign from the eligible leads below."
                  : tab === "AWAITING_REVIEW"
                    ? "Nothing needs attention."
                    : "Nothing here."
              }
              columns={[
                {
                  key: "recipient_email",
                  header: "To",
                  render: (d) => (
                    <div className="min-w-0">
                      <p className="font-medium text-slate-900">{d.business_name || "—"}</p>
                      <p className="break-all text-xs text-slate-500">{d.recipient_email}</p>
                    </div>
                  ),
                },
                {
                  key: "campaign_id",
                  header: "Campaign",
                  value: (d) => campaignById.get(d.campaign_id || "")?.name || d.campaign_id || "",
                  render: (d) => <span className="text-xs">{campaignById.get(d.campaign_id || "")?.name || d.campaign_id || <span className="text-slate-400">—</span>}</span>,
                },
                { key: "proposal_category", header: "Service", render: (d) => d.proposal_category || <span className="text-slate-400">General</span> },
                { key: "subject", header: "Subject", render: (d) => <span className="line-clamp-2">{d.subject}</span> },
                { key: "contact_state", header: "Contact", render: (d) => <ContactBadge state={d.contact_state} /> },
                { key: "fit", header: "Fit", hidden: true, value: (d) => d.context?.prospect_fit, render: (d) => <FitBadge fit={d.context?.prospect_fit} /> },
                {
                  key: "sender_account_id",
                  header: "From",
                  hidden: true,
                  value: (d) => accountById.get(d.sender_account_id ?? -1)?.from_email || "",
                  render: (d) => <span className="text-xs">{accountById.get(d.sender_account_id ?? -1)?.from_email || <span className="text-rose-600">not set</span>}</span>,
                },
                { key: "status", header: "Status", render: (d) => <StatusBadge status={d.status} title={d.error || undefined} /> },
              ]}
            />
          </Card>

          <Card
            title={`Eligible leads (${sendable.length})`}
            description="Qualified leads with a valid email that were never emailed. Tick the ones to include in a new campaign."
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
                primary: ["business_name", "email", "proposal_category", "prospect_fit", "lead_score", "city", "state"],
                extra: [
                  {
                    key: "_draft",
                    header: "Email",
                    value: (l) => openDraftByLead.get(l.id as number)?.status || "",
                    render: (l) => {
                      const d = openDraftByLead.get(l.id as number);
                      return d ? (
                        <button
                          className="text-xs text-brand-700 underline"
                          onClick={(e) => {
                            e.stopPropagation();
                            setEditorId(d.id);
                          }}
                        >
                          <StatusBadge status={d.status} />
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
                  <Link href="/" className="text-brand-700 underline">
                    run Find &amp; Qualify Leads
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
          setDrafts((prev) => prev.map((x) => (x.id === d.id ? d : x)));
          setConfirmIds([d.id]);
        }}
        accounts={accounts}
        proposals={proposals}
        recipientTypes={recipientTypes}
      />

      <SendConfirmModal
        drafts={confirmIds === null ? null : confirmDrafts}
        accounts={accounts}
        dryRun={dryRun}
        onCancel={() => setConfirmIds(null)}
        onRemove={(id) => {
          setConfirmIds((ids) => (ids || []).filter((x) => x !== id));
          setSelectedReady((s) => {
            const n = new Set(s);
            n.delete(id);
            return n;
          });
        }}
        onConfirm={(ids) => {
          setConfirmIds(null);
          sender.start(ids);
        }}
      />
    </>
  );
}
