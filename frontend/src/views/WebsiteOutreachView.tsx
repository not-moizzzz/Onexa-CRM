"use client";

import { useCallback, useEffect, useState } from "react";
import { DataTable } from "@/components/DataTable";
import { accountLabel, DecisionBadge, FIT_LABELS, SendConfirmModal, SendResultCard, StatusBadge, TONES } from "@/components/drafts";
import { Alert, Badge, Button, Card, Field, inputCls, PageHeader } from "@/components/ui";
import { JobPanel } from "@/components/shell";
import { DraftWorkspace, useEmailRefs } from "@/components/workspace";
import { useAppState } from "@/lib/app-state";
import { useDraftSender } from "@/components/drafts";
import { api, ApiError } from "@/lib/api";
import { formatDate, websiteHref } from "@/lib/format";
import type { WebsiteBatchRow, WebsiteRecent, WebsiteResult } from "@/lib/types";

const errMsg = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

const DECISION_TEXT: Record<string, { tone: "success" | "error" | "warning"; title: string }> = {
  relevant: { tone: "success", title: "Relevant prospect" },
  not_relevant: { tone: "error", title: "Not a relevant prospect" },
  insufficient_information: { tone: "warning", title: "Not enough information to decide" },
};

export default function WebsiteOutreachView() {
  const { dataVersion } = useAppState();
  const refs = useEmailRefs();

  const [url, setUrl] = useState("");
  const [notes, setNotes] = useState("");
  const [analyzing, setAnalyzing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<WebsiteResult | null>(null);
  const [bulkUrls, setBulkUrls] = useState("");
  const [bulkRows, setBulkRows] = useState<WebsiteBatchRow[]>([]);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [bulkProgress, setBulkProgress] = useState(0);
  const [selectedBulkIds, setSelectedBulkIds] = useState<Set<number>>(new Set());
  const [bulkWriteMessage, setBulkWriteMessage] = useState("");
  const [bulkDrafts, setBulkDrafts] = useState<import("@/lib/types").Draft[]>([]);
  const [bulkCreateBusy, setBulkCreateBusy] = useState(false);
  const [sendConfirmOpen, setSendConfirmOpen] = useState(false);

  const [recent, setRecent] = useState<WebsiteRecent[]>([]);
  const [recentLoading, setRecentLoading] = useState(true);

  // Email form
  const [recipient, setRecipient] = useState("");
  const [serviceId, setServiceId] = useState("");
  const [tone, setTone] = useState("");
  const [instructions, setInstructions] = useState("");
  const [account, setAccount] = useState<number | "">("");
  const [writing, setWriting] = useState(false);
  const [writeMsg, setWriteMsg] = useState<string | null>(null);

  // Override
  const [ovDecision, setOvDecision] = useState<"relevant" | "not_relevant">("relevant");
  const [ovNote, setOvNote] = useState("");
  const [ovBusy, setOvBusy] = useState(false);

  const [editorId, setEditorId] = useState<number | null>(null);

  const loadRecent = useCallback(async () => {
    setRecentLoading(true);
    try {
      setRecent((await api.websiteRecent()).items);
    } catch {
      /* the list is optional */
    } finally {
      setRecentLoading(false);
    }
  }, []);

  const sender = useDraftSender(() => {
    loadRecent();
    setSendConfirmOpen(false);
    api.drafts(undefined, "WEBSITE-OUTREACH").then(({ drafts }) => setBulkDrafts(drafts.filter((d) => bulkDrafts.some((old) => old.id === d.id)))).catch(() => undefined);
  });

  useEffect(() => {
    loadRecent();
    const extracted = new URLSearchParams(window.location.search).get("extractUrls");
    if (extracted) setBulkUrls(extracted);
  }, [loadRecent, dataVersion]);

  const show = (r: WebsiteResult) => {
    setResult(r);
    setError(null);
    setWriteMsg(null);
    const a = r.analysis;
    setRecipient(r.lead.email || a.site.contacts.emails[0] || "");
    setServiceId(a.recommended_service_id || "");
    setOvDecision(a.decision === "relevant" ? "not_relevant" : "relevant");
    setOvNote("");
    if (!url) setUrl(a.site.url);
  };

  const analyze = async (withNotes: boolean) => {
    setAnalyzing(true);
    setError(null);
    try {
      show(await api.analyzeWebsite(url, withNotes ? notes : ""));
      loadRecent();
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setAnalyzing(false);
    }
  };

  const checkBulk = async () => {
    const entered = bulkUrls.split(/\r?\n/).map((item) => item.trim()).filter(Boolean);
    if (!entered.length) return setError("Paste at least one website URL, one per line.");
    const urls: string[] = [];
    const seen = new Set<string>();
    for (const item of entered) {
      const raw = /^https?:\/\//i.test(item) ? item : `https://${item}`;
      try {
        const parsed = new URL(raw);
        if (!['http:', 'https:'].includes(parsed.protocol) || !parsed.hostname.includes('.')) throw new Error();
        const normalized = parsed.toString();
        const key = `${parsed.protocol}//${parsed.host}${parsed.pathname.replace(/\/$/, "")}`.toLowerCase();
        if (!seen.has(key)) { seen.add(key); urls.push(normalized); }
      } catch { /* invalid URLs are still sent for server validation and row-level errors */
        urls.push(item);
      }
    }
    if (urls.length > 50) return setError("Check at most 50 websites per batch.");
    setBulkBusy(true); setBulkProgress(0); setBulkRows([]); setSelectedBulkIds(new Set()); setBulkWriteMessage(""); setError(null);
    const timer = window.setInterval(() => {
      setBulkProgress((p) => Math.min(urls.length - 1, p + 1));
    }, 300);
    try {
      const response = await api.analyzeWebsites(urls);
      setBulkRows(response.results);
      setBulkProgress(urls.length);
      loadRecent();
    } catch (e) { setError(errMsg(e)); }
    finally { clearInterval(timer); setBulkBusy(false); }
  };

  const relevantRows = bulkRows.filter((row) => row.status === "ok" && row.lead && row.analysis &&
    (row.analysis.override?.decision || row.analysis.decision) === "relevant");
  const eligibleRows = relevantRows.filter((row) => row.lead &&
    ["VALID", "VERIFIED"].includes(String(row.lead.email_status || "").toUpperCase()) &&
    !!String(row.lead.email || "").trim());
  const eligibleLeadIds = new Set(eligibleRows.map((row) => row.lead!.id as number));
  const toggleBulkSelection = (id: number, checked: boolean) => {
    if (!eligibleLeadIds.has(id)) return;
    setSelectedBulkIds((prev) => {
      const next = new Set([...prev].filter((selectedId) => eligibleLeadIds.has(selectedId)));
      if (checked) next.add(id); else next.delete(id);
      return next;
    });
  };
  const writeBulk = async () => {
    const targets = eligibleRows.filter((row) => selectedBulkIds.has(row.lead!.id as number));
    if (!targets.length) return;
    setBulkCreateBusy(true); setBulkWriteMessage(""); setError(null);
    try {
      const result = await api.createWebsiteDraftsBatch({
        lead_ids: targets.map((row) => row.lead!.id as number), tone, instructions,
        sender_account_id: account === "" ? null : account,
      });
      const drafts = result.results.flatMap((item) => item.draft ? [item.draft] : []);
      setBulkDrafts(drafts.filter((d) => d.status === "APPROVED" || d.status === "AWAITING_REVIEW"));
      setBulkWriteMessage(`${result.created} new draft${result.created === 1 ? "" : "s"} generated; ${result.existing} already-existing draft${result.existing === 1 ? "" : "s"}; ${result.skipped} skipped. Review the drafts below. Sending remains subject to the selected account's limits, suppression, and approval checks.`);
      loadRecent();
    } catch (e) { setError(errMsg(e)); }
    finally { setBulkCreateBusy(false); }
  };

  const write = async () => {
    if (!result) return;
    setWriting(true);
    setError(null);
    setWriteMsg(null);
    try {
      const r = await api.websiteDraft(result.lead.id as number, {
        recipient_email: recipient,
        service_id: serviceId || undefined,
        tone,
        instructions,
        sender_account_id: account === "" ? null : account,
      });
      if (r.existing) setWriteMsg("An email to this company already exists, so it was opened instead of writing a second one.");
      setEditorId(r.draft.id);
      setResult({ ...result, open_draft: { id: r.draft.id, status: r.draft.status } });
      loadRecent();
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setWriting(false);
    }
  };

  const override = async (decision: "relevant" | "not_relevant" | null) => {
    if (!result) return;
    setOvBusy(true);
    setError(null);
    try {
      show(await api.overrideWebsite(result.lead.id as number, decision, ovNote));
      loadRecent();
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setOvBusy(false);
    }
  };

  const a = result?.analysis;
  const effective = a ? a.override?.decision || a.decision : null;
  const services = refs.options?.services || [];

  return (
    <>
      <PageHeader
        title="Website-Based Smart Outreach"
        description="Analyze a company's website, assess its relevance to US Archit, and generate a context-based email."
      />
      {refs.error && (
        <div className="mb-4">
          <Alert tone="error">{refs.error}</Alert>
        </div>
      )}

      <div className="grid gap-6 xl:grid-cols-[420px_1fr]">
        <div className="space-y-6">
          <Card title="1. Company website" description="Only the public website is read (home page plus about, services, projects and contact pages).">
            <form
              className="space-y-4"
              onSubmit={(e) => {
                e.preventDefault();
                analyze(false);
              }}
            >
              <Field label="Website address" htmlFor="w-url">
                <input id="w-url" className={inputCls} value={url} placeholder="www.company.com" onChange={(e) => setUrl(e.target.value)} />
              </Field>
              <Button type="submit" className="w-full" loading={analyzing} disabled={!url.trim()}>
                🔎 Analyze website
              </Button>
              <p className="text-xs text-slate-500">Takes up to a minute for slow websites.</p>
            </form>
          </Card>

          <Card title="Bulk website relevance check" description="Paste up to 50 websites, one per line. Each website is checked independently; failures do not stop the batch.">
            <div className="space-y-3">
              <Field label="Website URLs" htmlFor="w-bulk-urls" hint="Duplicates are removed. Use public http/https websites only.">
                <textarea id="w-bulk-urls" rows={5} className={inputCls} value={bulkUrls} onChange={(e) => setBulkUrls(e.target.value)} placeholder={'https://company-one.com\ncompany-two.com'} />
              </Field>
              <Button className="w-full" onClick={checkBulk} loading={bulkBusy} disabled={!bulkUrls.trim()}>
                Check websites for relevance
              </Button>
              {bulkBusy && <div className="space-y-2" role="status" aria-live="polite">
                <p className="text-xs text-slate-600">Checking site {Math.min(bulkProgress + 1, bulkUrls.split(/\r?\n/).filter((x) => x.trim()).length)} of {bulkUrls.split(/\r?\n/).filter((x) => x.trim()).length}…</p>
                <div className="h-2 overflow-hidden rounded-full bg-slate-100"><div className="h-full animate-pulse rounded-full bg-cube-green" style={{ width: `${Math.max(8, (bulkProgress / Math.max(1, bulkUrls.split(/\r?\n/).filter((x) => x.trim()).length)) * 100)}%` }} /></div>
              </div>}
            </div>
          </Card>

          {a && effective === "relevant" && (
            <Card title="3. Write the email" description="Uses only facts verified on the website. You review it before anything is sent.">
              <div className="space-y-4">
                {result?.open_draft && (
                  <Alert tone="info">
                    This company already has an email ({<StatusBadge status={result.open_draft.status} />}).{" "}
                    <button className="font-semibold underline" onClick={() => setEditorId(result.open_draft!.id)}>
                      Open it
                    </button>
                  </Alert>
                )}
                <Field label="Send to" htmlFor="w-to" hint={a.site.contacts.emails.length ? "Addresses found on the website are suggested." : "No email address was found on the website; type one."}>
                  <input id="w-to" list="w-emails" className={inputCls} value={recipient} onChange={(e) => setRecipient(e.target.value)} placeholder="name@company.com" />
                  <datalist id="w-emails">
                    {a.site.contacts.emails.map((e) => (
                      <option key={e} value={e} />
                    ))}
                  </datalist>
                </Field>
                <Field label="Service to offer" htmlFor="w-service" hint={a.recommended_service ? `AI recommendation: ${a.recommended_service}` : "Choose the service that fits best."}>
                  <select id="w-service" className={inputCls} value={serviceId} onChange={(e) => setServiceId(e.target.value)}>
                    <option value="">— choose a service —</option>
                    {services.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.id}. {s.category}
                        {s.id === a.recommended_service_id ? " (recommended)" : ""}
                      </option>
                    ))}
                  </select>
                </Field>
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field label="Tone" htmlFor="w-tone">
                    <select id="w-tone" className={inputCls} value={tone} onChange={(e) => setTone(e.target.value)}>
                      {TONES.map((t) => (
                        <option key={t.key} value={t.key}>
                          {t.label}
                        </option>
                      ))}
                    </select>
                  </Field>
                  <Field label="Send from" htmlFor="w-account">
                    <select id="w-account" className={inputCls} value={account} onChange={(e) => setAccount(e.target.value ? Number(e.target.value) : "")}>
                      <option value="">Default account</option>
                      {refs.accounts.map((x) => (
                        <option key={x.id} value={x.id} disabled={!x.is_active}>
                          {accountLabel(x)}
                        </option>
                      ))}
                    </select>
                  </Field>
                </div>
                <Field label="Extra instructions (optional)" htmlFor="w-instr" hint='e.g. "Mention we can start with one small project".'>
                  <input id="w-instr" className={inputCls} value={instructions} maxLength={1000} onChange={(e) => setInstructions(e.target.value)} />
                </Field>
                <Button className="w-full" onClick={write} loading={writing} disabled={!recipient.trim() || !serviceId}>
                  ✎ Write email
                </Button>
                {writeMsg && <Alert tone="info">{writeMsg}</Alert>}
              </div>
            </Card>
          )}

          {a && (
            <Card title="Your decision" description="You can overrule the AI. Your decision is saved next to the AI’s, not instead of it.">
              {a.override ? (
                <div className="space-y-3 text-sm">
                  <p>
                    You marked this company as <DecisionBadge decision={a.override.decision} /> on {formatDate(a.override.at)}: “{a.override.note}”. The AI said{" "}
                    <DecisionBadge decision={a.decision} />.
                  </p>
                  <Button variant="secondary" onClick={() => override(null)} loading={ovBusy}>
                    Remove my decision (use the AI’s)
                  </Button>
                </div>
              ) : (
                <div className="space-y-3">
                  <Field label="Mark this company as" htmlFor="ov-dec">
                    <select id="ov-dec" className={inputCls} value={ovDecision} onChange={(e) => setOvDecision(e.target.value as "relevant" | "not_relevant")}>
                      <option value="relevant">Relevant — I want to contact them</option>
                      <option value="not_relevant">Not relevant — don’t contact them</option>
                    </select>
                  </Field>
                  <Field label="Reason (required)" htmlFor="ov-note">
                    <input id="ov-note" className={inputCls} value={ovNote} maxLength={500} placeholder="e.g. They told us they are planning an extension" onChange={(e) => setOvNote(e.target.value)} />
                  </Field>
                  <Button variant="secondary" onClick={() => override(ovDecision)} loading={ovBusy} disabled={ovNote.trim().length < 3}>
                    Save my decision
                  </Button>
                </div>
              )}
            </Card>
          )}
        </div>

        <div className="min-w-0 space-y-6">
          {error && (
            <Alert tone="error" onClose={() => setError(null)}>
              {error}
            </Alert>
          )}

          {bulkRows.length > 0 && <Card title={`Bulk results (${bulkRows.length})`} description={`${relevantRows.length} relevant · ${bulkRows.filter((r) => r.status === "error" || r.status === "duplicate").length} errors or duplicates`}>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
              <label className="flex items-center gap-2 text-sm font-medium text-brand-900">
                <input type="checkbox" checked={eligibleRows.length > 0 && eligibleRows.every((r) => selectedBulkIds.has(r.lead!.id as number))} onChange={(e) => setSelectedBulkIds(e.target.checked ? new Set(eligibleRows.map((r) => r.lead!.id as number)) : new Set())} />
                Select all eligible ({eligibleRows.length})
              </label>
              <Button onClick={writeBulk} loading={bulkCreateBusy} disabled={!selectedBulkIds.size}>Generate emails for selected ({selectedBulkIds.size})</Button>
            </div>
            {bulkWriteMessage && <Alert tone="info">{bulkWriteMessage}</Alert>}
            {bulkDrafts.length > 0 && <section className="mb-4 space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-3" aria-label="Generated bulk email previews">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div><h3 className="font-semibold text-brand-900">Generated emails for review ({bulkDrafts.length})</h3><p className="text-xs text-slate-600">Each message uses the existing review-before-send workflow. Only APPROVED drafts can send.</p></div>
                <Button variant="danger" onClick={() => setSendConfirmOpen(true)} disabled={!bulkDrafts.some((d) => d.status === "APPROVED") || sender.starting || sender.job.running}>Send All Emails</Button>
              </div>
              {bulkDrafts.map((draft) => <details key={draft.id} className="rounded-md border border-slate-200 bg-white p-3">
                <summary className="cursor-pointer text-sm font-medium text-brand-900">{draft.business_name || draft.recipient_email} · {draft.recipient_email} · {draft.status}</summary>
                <p className="mt-2 text-xs font-semibold">{draft.subject}</p>
                <pre className="mt-1 whitespace-pre-wrap text-xs font-sans">{draft.body}</pre>
                {draft.status !== "APPROVED" && <p className="mt-2 text-xs text-amber-700">Review/approve this draft before it can be included in Send All Emails.</p>}
              </details>)}
              {sender.error && <Alert tone="error">{sender.error}</Alert>}
              <JobPanel job={sender.job.job} error={sender.job.error} title="Bulk email sending" />
              {sender.result && <SendResultCard result={sender.result} />}
              <SendConfirmModal
                drafts={sendConfirmOpen ? bulkDrafts.filter((d) => d.status === "APPROVED") : null}
                accounts={refs.accounts}
                dryRun={sender.dryRun}
                onCancel={() => setSendConfirmOpen(false)}
                onRemove={(id) => setBulkDrafts((items) => items.filter((d) => d.id !== id))}
                onConfirm={(ids) => { setSendConfirmOpen(false); void sender.start(ids); }}
              />
            </section>}
            <ul className="max-h-[60vh] divide-y divide-slate-100 overflow-y-auto rounded-lg border border-slate-200">
              {bulkRows.map((row, i) => {
                const decision = row.analysis?.override?.decision || row.analysis?.decision;
                const isRelevant = row.status === "ok" && decision === "relevant" && !!row.lead;
                const isEligible = isRelevant && ["VALID", "VERIFIED"].includes(String(row.lead?.email_status || "").toUpperCase()) && !!String(row.lead?.email || "").trim();
                const id = row.lead?.id as number | undefined;
                return <li key={`${row.url}-${i}`} className="flex flex-wrap items-start gap-3 px-3 py-3 text-sm">
                  {isEligible && id != null && <input aria-label={`Select ${row.lead?.business_name || row.url}`} type="checkbox" checked={selectedBulkIds.has(id)} onChange={(e) => toggleBulkSelection(id, e.target.checked)} />}
                  <div className="min-w-0 flex-1">
                    <p className="font-medium text-brand-900">{row.lead?.business_name || row.analysis?.company_name || row.url}</p>
                    <a className="break-all text-xs text-brand-700 hover:underline" href={websiteHref(row.url)} target="_blank" rel="noreferrer">{row.url}</a>
                    <p className="mt-1 text-xs text-slate-600">{row.status === "error" || row.status === "duplicate" ? row.error : row.analysis?.explanation || "No verified reason available."}</p>
                  </div>
                  {row.status === "ok" && <DecisionBadge decision={decision || "insufficient_information"} />}
                  {isRelevant && !isEligible && <Badge value="NO VERIFIED EMAIL" />}
                  {row.status === "ok" && !isRelevant && <Badge value="NOT SELECTABLE" />}
                  {row.status !== "ok" && <Badge value={row.status === "duplicate" ? "DUPLICATE" : "ERROR"} />}
                  {row.status === "ok" && row.lead && <Button variant="secondary" className="px-2 py-1 text-xs" onClick={() => show({lead: row.lead!, analysis: row.analysis!, open_draft: row.open_draft || null})}>Review</Button>}
                </li>;
              })}
            </ul>
          </Card>}

          {!a && !analyzing && (
            <Card>
              <p className="text-sm text-slate-500">
                Enter a website and click <strong>Analyze website</strong>. The AI decides whether the company is <Badge value="Relevant" />,{" "}
                <Badge value="Not relevant" /> or there is <Badge value="Insufficient information" />, shows the evidence it found on the website, and suggests
                the best US Archit service. An email is only written for relevant companies.
              </p>
            </Card>
          )}

          {a && (
            <Card
              title={`2. Result: ${a.company_name || result?.lead.business_name || a.site.url}`}
              description={
                <>
                  <a href={websiteHref(a.site.final_url || a.site.url)} target="_blank" rel="noreferrer" className="text-brand-700 hover:underline">
                    {a.site.final_url || a.site.url}
                  </a>{" "}
                  · analysed {formatDate(a.analyzed_at)}
                </>
              }
            >
              <div className="space-y-4 text-sm">
                <Alert tone={DECISION_TEXT[a.decision].tone} title={`AI decision: ${DECISION_TEXT[a.decision].title}`}>
                  <p>{a.explanation}</p>
                  {a.decision !== "insufficient_information" && <p className="mt-1 text-xs">Confidence: {a.confidence}</p>}
                  {a.override && (
                    <p className="mt-1 font-medium">
                      Overridden by a team member → <DecisionBadge decision={a.override.decision} />
                    </p>
                  )}
                </Alert>

                {a.decision === "insufficient_information" && !a.override && (
                  <div className="space-y-3 rounded-lg bg-slate-50 p-3">
                    <p className="font-medium text-brand-900">What you can do</p>
                    <ul className="list-disc pl-5 text-slate-600">
                      <li>Check the address and analyze again, or try later if the website was down.</li>
                      <li>Add what you know about the company below. It is sent to the AI clearly labelled as your information, not website facts.</li>
                    </ul>
                    {a.missing_information && <p className="text-xs text-slate-500">The AI would need: {a.missing_information}</p>}
                    <Field label="What you know about this company" htmlFor="w-notes">
                      <textarea id="w-notes" rows={3} className={inputCls} value={notes} maxLength={2000} onChange={(e) => setNotes(e.target.value)} placeholder="e.g. They build custom homes in Dayton and do their own permit drawings." />
                    </Field>
                    <div className="flex flex-wrap gap-2">
                      <Button variant="secondary" onClick={() => analyze(true)} loading={analyzing} disabled={!notes.trim()}>
                        Analyze again with my notes
                      </Button>
                      <Button variant="ghost" onClick={() => analyze(false)} loading={analyzing}>
                        Retry website
                      </Button>
                    </div>
                  </div>
                )}

                {a.decision === "not_relevant" && !a.override && (
                  <p className="text-slate-600">No sales email is written for companies that don’t need US Archit’s services. If you know better, use “Your decision”.</p>
                )}

                {a.decision === "relevant" && a.recommended_service && (
                  <div>
                    <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Best-fitting service</p>
                    <p className="font-medium text-slate-900">{a.recommended_service}</p>
                    {a.service_fit_reason && <p className="text-slate-600">{a.service_fit_reason}</p>}
                    <p className="mt-1 text-xs text-slate-500">Prospect type: {FIT_LABELS[a.prospect_fit] || a.prospect_fit}</p>
                  </div>
                )}

                {a.evidence.length > 0 && (
                  <div>
                    <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Evidence (checked word-for-word against the website)</p>
                    <ul className="mt-1 space-y-1.5">
                      {a.evidence.map((e, i) => (
                        <li key={i} className="border-l-2 border-brand-200 pl-3">
                          <span className="italic">“{e.quote}”</span>{" "}
                          <span className="text-xs text-slate-400">{e.source === "team notes" ? "— your notes" : e.url ? `— ${e.url.replace(/^https?:\/\/[^/]+/, "") || "/"}` : ""}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                {(a.business_type || a.services_offered.length > 0 || a.project_types.length > 0 || a.target_customers) && (
                  <dl className="grid gap-x-4 gap-y-2 sm:grid-cols-2">
                    {a.business_type && (
                      <div>
                        <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">Business type</dt>
                        <dd>{a.business_type}</dd>
                      </div>
                    )}
                    {a.target_customers && (
                      <div>
                        <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">Their customers</dt>
                        <dd>{a.target_customers}</dd>
                      </div>
                    )}
                    {a.services_offered.length > 0 && (
                      <div>
                        <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">Services they offer</dt>
                        <dd>{a.services_offered.join(", ")}</dd>
                      </div>
                    )}
                    {a.project_types.length > 0 && (
                      <div>
                        <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">Project types</dt>
                        <dd>{a.project_types.join(", ")}</dd>
                      </div>
                    )}
                  </dl>
                )}

                {(a.site.contacts.emails.length > 0 || a.site.contacts.phones.length > 0) && (
                  <p className="text-xs text-slate-600">
                    Public contacts found: {[...a.site.contacts.emails, ...a.site.contacts.phones].join(" · ")}
                  </p>
                )}

                {a.checks.length > 0 && (
                  <Alert tone="warning" title="Safety checks on the AI’s answer">
                    <ul className="list-disc pl-4">
                      {a.checks.map((c) => (
                        <li key={c}>{c}</li>
                      ))}
                    </ul>
                  </Alert>
                )}

                <details className="text-xs text-slate-500">
                  <summary className="cursor-pointer">Pages read ({a.site.pages.length})</summary>
                  <ul className="mt-1 list-disc pl-4">
                    {a.site.pages.map((p) => (
                      <li key={p.url} className="break-all">
                        {p.url} {p.title && `— ${p.title}`}
                      </li>
                    ))}
                    {a.site.failed_pages.map((p) => (
                      <li key={p.url} className="break-all text-slate-400">
                        {p.url} — not available ({p.error})
                      </li>
                    ))}
                  </ul>
                </details>
              </div>
            </Card>
          )}

          <Card title="Recently analysed" description="Click a company to see its analysis again." actions={<Button variant="secondary" onClick={loadRecent} loading={recentLoading}>Refresh</Button>}>
            <DataTable<WebsiteRecent>
              testId="website-recent"
              rows={recent}
              rowKey={(r) => r.lead_id}
              loading={recentLoading}
              onRowClick={(r) =>
                api
                  .websiteLead(r.lead_id)
                  .then((x) => {
                    setUrl(x.analysis.site.url);
                    show(x);
                  })
                  .catch((e) => setError(errMsg(e)))
              }
              emptyMessage="No websites analysed yet."
              columns={[
                {
                  key: "business_name",
                  header: "Company",
                  render: (r) => (
                    <div className="min-w-0">
                      <p className="font-medium text-slate-900">{r.business_name || "—"}</p>
                      <p className="break-all text-xs text-slate-500">{r.website.replace(/^https?:\/\//, "").replace(/\/$/, "")}</p>
                    </div>
                  ),
                },
                {
                  key: "effective_decision",
                  header: "Decision",
                  render: (r) => (
                    <span className="flex flex-wrap items-center gap-1">
                      <DecisionBadge decision={r.effective_decision} />
                      {r.overridden && <span className="text-xs text-slate-500">(your decision)</span>}
                    </span>
                  ),
                },
                { key: "recommended_service", header: "Service" },
                {
                  key: "open_draft",
                  header: "Email",
                  value: (r) => (r.email_sent ? "sent" : r.open_draft?.status || ""),
                  render: (r) =>
                    r.email_sent ? (
                      <Badge value="Sent" />
                    ) : r.open_draft ? (
                      <button
                        className="underline"
                        onClick={(e) => {
                          e.stopPropagation();
                          setEditorId(r.open_draft!.id);
                        }}
                      >
                        <StatusBadge status={r.open_draft.status} />
                      </button>
                    ) : (
                      <span className="text-slate-400">—</span>
                    ),
                },
                { key: "analyzed_at", header: "Analysed", render: (r) => formatDate(r.analyzed_at) },
              ]}
            />
          </Card>
        </div>
      </div>

      <DraftWorkspace draftId={editorId} onClose={() => setEditorId(null)} onChanged={loadRecent} accounts={refs.accounts} proposals={refs.proposals} />
    </>
  );
}
