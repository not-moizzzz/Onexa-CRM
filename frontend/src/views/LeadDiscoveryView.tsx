"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { websiteHref } from "@/lib/format";
import { canAnalyzeDirectoryLead } from "@/lib/directoryIntelligence";
import type { Lead } from "@/lib/types";
import { Alert, Badge, Button, Card, Field, inputCls, PageHeader } from "@/components/ui";
import CampaignSetupView from "./CampaignSetupView";
import { clearCampaignSession, readCampaignSession, startCampaignSession } from "@/lib/campaign-session";
import { emailStatusLabel, websiteStatusLabel } from "@/lib/website-status";

const SECTIONS = [
  { id: "WITH_WEBSITE_EMAIL", label: "With websites", desc: "Usable email, website confirmed working." },
  { id: "WITHOUT_WEBSITE_EMAIL", label: "Without websites", desc: "Usable email, confirmed to have no website." },
  { id: "DISCARDED_NO_WEBSITE_EMAIL", label: "Not eligible", desc: "No usable email, discarded, or website unconfirmed." },
] as const;
/** Stored lists arrive either parsed or as JSON text ('["Foursquare"]'). */
function textList(value: unknown): string[] {
  let v = value;
  if (typeof v === "string") {
    const t = v.trim();
    if (!t) return [];
    try { v = JSON.parse(t); } catch { return [t]; }
  }
  if (typeof v === "string") return [v];
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string" && Boolean(x.trim())) : [];
}

/** Where the saved email was found (email provenance), e.g. "Contact page". */
function emailSource(lead: any): string {
  let rows: unknown = lead.email_sources;
  if (typeof rows === "string") { try { rows = JSON.parse(rows); } catch { return ""; } }
  if (!Array.isArray(rows)) return "";
  const email = String(lead.email || "").toLowerCase();
  const row: any = rows.find((r: any) => r && String(r.email || "").toLowerCase() === email) || rows.find((r: any) => r?.selected);
  if (!row) return "";
  return String(row.origin || textList(row.sources).join(", ") || "");
}

/** Address plus any city/county/state/country it does not already contain. */
function locationText(lead: any): string {
  const address = String(lead.address || "").trim();
  const seen = address.toLowerCase();
  const extra = [lead.city, lead.state, lead.country === "United States" ? "" : lead.country, lead.zip_code]
    .map((x) => String(x || "").trim())
    .filter((x) => x && !seen.includes(x.toLowerCase()));
  return [address, ...extra].filter(Boolean).join(", ");
}

const PENDING_CAMPAIGN_KEY = "onexa.pending-discovery-campaign";
const PAGE_SIZE = 100;

function businessIntelligence(lead: Lead): Record<string, unknown> | null {
  const raw = lead.ai_analysis;
  if (raw && typeof raw === "object") return raw as Record<string, unknown>;
  if (typeof raw === "string") {
    try { return JSON.parse(raw) as Record<string, unknown>; } catch { return null; }
  }
  return null;
}

export default function LeadDiscoveryView() {
  const router = useRouter();
  const pendingCampaignHandled = useRef(false);
  const loadRequestId = useRef(0);
  const auxiliaryRequestId = useRef(0);
  const [section, setSection] = useState<string>("WITH_WEBSITE_EMAIL");
  const [leads, setLeads] = useState<Lead[]>([]);
  const [total, setTotal] = useState(0);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [drafts, setDrafts] = useState<any[]>([]);
  const [accounts, setAccounts] = useState<any[]>([]);
  const [selected, setSelected] = useState<number[]>([]);
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [page, setPage] = useState(0);
  const [accountId, setAccountId] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [validatingSelection, setValidatingSelection] = useState(false);
  const [loadingLeads, setLoadingLeads] = useState(false);
  const [auxiliaryError, setAuxiliaryError] = useState("");
  const [analyzingLeadId, setAnalyzingLeadId] = useState<number | null>(null);
  const [message, setMessage] = useState("");
  const [campaignStep, setCampaignStep] = useState(false);
  const [campaignLeads, setCampaignLeads] = useState<Lead[]>([]);
  const [campaignLeadIds, setCampaignLeadIds] = useState<number[]>([]);
  const [campaignSearchCriteria, setCampaignSearchCriteria] = useState<{ keyword?: string; state?: string; county?: string } | null>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedQuery(query.trim());
      setPage(0);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [query]);

  const loadAuxiliary = useCallback(async () => {
    const requestId = ++auxiliaryRequestId.current;
    const results = await Promise.allSettled([
      api.discoveryDrafts("WEBSITE"),
      api.discoveryDrafts("EMAIL"),
      api.accounts(),
    ]);
    if (requestId !== auxiliaryRequestId.current) return;
    const [websiteResult, emailResult, accountResult] = results;
    const failures: string[] = [];
    if (websiteResult.status === "fulfilled" && emailResult.status === "fulfilled") {
      setDrafts([...websiteResult.value.drafts, ...emailResult.value.drafts]);
    } else failures.push("draft history");
    if (accountResult.status === "fulfilled") {
      setAccounts(accountResult.value.accounts.filter((account: any) => account.is_active));
    } else failures.push("sender accounts");
    setAuxiliaryError(failures.length ? `Could not load ${failures.join(" and ")}; business records are still available.` : "");
  }, []);

  const load = useCallback(async (requestedPage = page) => {
    const requestId = ++loadRequestId.current;
    setLoadingLeads(true);
    setError("");

    const leadRequest = api.discoveryLeads(section, debouncedQuery, PAGE_SIZE, requestedPage * PAGE_SIZE)
      .then((data) => {
        if (requestId !== loadRequestId.current) return;
        setLeads((current) => {
          if (requestedPage === 0) return data.leads;
          const merged = new Map(current.map((lead) => [Number(lead.id), lead]));
          data.leads.forEach((lead) => merged.set(Number(lead.id), lead));
          return [...merged.values()];
        });
        setTotal(data.total);
        setCounts(data.counts);
      })
      .catch((e) => {
        if (requestId === loadRequestId.current) setError(e instanceof ApiError ? e.message : String(e));
      })
      .finally(() => {
        if (requestId === loadRequestId.current) setLoadingLeads(false);
      });

    await leadRequest;
  }, [section, debouncedQuery, page]);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => { void loadAuxiliary(); }, [loadAuxiliary]);
  useEffect(() => { setSelected([]); }, [section, query]);

  useEffect(() => {
    if (pendingCampaignHandled.current) return;
    pendingCampaignHandled.current = true;
    const fromHandoff = new URLSearchParams(window.location.search).get("campaignSetup") === "1";
    let ids: number[] = [];
    let criteria: { keyword?: string; state?: string; county?: string } | null | undefined;
    if (fromHandoff) {
      const raw = sessionStorage.getItem(PENDING_CAMPAIGN_KEY);
      sessionStorage.removeItem(PENDING_CAMPAIGN_KEY);
      router.replace("/discovery", { scroll: false });
      if (!raw) {
        setError("Campaign setup could not load the selected businesses. Return to Google leads and select them again.");
        return;
      }
      try {
        const pending = JSON.parse(raw) as { lead_ids?: number[]; search_criteria?: { keyword?: string; state?: string; county?: string } };
        ids = Array.isArray(pending.lead_ids) ? pending.lead_ids.filter((id) => Number.isFinite(Number(id))).map(Number) : [];
        criteria = pending.search_criteria;
        if (!ids.length) throw new Error("No selected businesses were included.");
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e));
        return;
      }
    } else {
      // A page refresh during Campaign Setup: reopen it for the same businesses.
      const saved = readCampaignSession();
      if (!saved) return;
      ids = saved.lead_ids;
      criteria = saved.search_criteria;
    }
    setBusy(true);
    void api.validateDiscoveryCampaignSelection(ids).then((selection) => {
      if (selection.rejected.length) {
        if (!fromHandoff) clearCampaignSession();
        setError(selection.rejected.map((item) => `${item.business_name}: ${item.reason}`).join(" "));
        return;
      }
      if (!selection.leads.length) {
        if (!fromHandoff) clearCampaignSession();
        return;
      }
      const leadIds = selection.leads.map((lead) => Number(lead.id));
      const searchCriteria = criteria || selection.search_criteria || null;
      if (fromHandoff) startCampaignSession(leadIds, searchCriteria);
      setCampaignLeads(selection.leads);
      setCampaignLeadIds(leadIds);
      setCampaignSearchCriteria(searchCriteria);
      setCampaignStep(true);
    }).catch((e) => {
      setError(e instanceof ApiError ? e.message : String(e));
    }).finally(() => setBusy(false));
  }, [router]);

  const draftsByLead = useMemo(() => new Map(drafts.map((draft) => [Number(draft.lead_id), draft])), [drafts]);
  const selectedSet = useMemo(() => new Set(selected), [selected]);
  const selectableLeads = useMemo(() => leads.filter((lead) => lead.draft_eligible), [leads]);
  const selectedDraftLeads = useMemo(() => selectableLeads.filter((lead) => selectedSet.has(Number(lead.id))), [selectableLeads, selectedSet]);
  const campaignEligibleLeads = useMemo(() => leads.filter((lead) => lead.draft_eligible && ["WEBSITE", "EMAIL"].includes(String(lead.business_lead_type))), [leads]);
  const selectedCampaignLeads = useMemo(() => campaignEligibleLeads.filter((lead) => selectedSet.has(Number(lead.id))), [campaignEligibleLeads, selectedSet]);
  const allLoadedSelected = leads.length > 0 && leads.every((lead) => selectedSet.has(Number(lead.id)));

  const toggle = (id: number) => setSelected((current) => current.includes(id) ? current.filter((item) => item !== id) : [...current, id]);
  const toggleAll = () => setSelected((current) => allLoadedSelected
    ? current.filter((id) => !leads.some((lead) => Number(lead.id) === id))
    : [...new Set([...current, ...leads.map((lead) => Number(lead.id))])]);

  const analyzeDirectoryLead = async (lead: Lead) => {
    const leadId = Number(lead.id);
    setError(""); setMessage(""); setAnalyzingLeadId(leadId);
    try {
      const result = lead.has_website && lead.website
        ? await api.analyzeWebsite(lead.website)
        : await api.analyzeDirectoryLead(leadId);
      // Analysis endpoints return the database lead; reload the discovery row
      // so computed fields like has_website/draft_eligible stay consistent.
      setPage(0);
      await load(0);
      setMessage(result.intelligence.status === "complete"
        ? `${lead.business_name || "Business"} research is complete.`
        : `${lead.business_name || "Business"} needs research review. No final recommendation was created.`);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally { setAnalyzingLeadId(null); }
  };

  const generateSelected = async () => {
    setError(""); setMessage("");
    if (!accountId) return setError("Select a connected sender account before generating drafts.");
    if (!selectedDraftLeads.length) return setError("Select at least one business with a verified email address.");
    if (selectedDraftLeads.length > 100) return setError("Generate drafts for at most 100 eligible businesses at a time.");
    setBusy(true);
    try {
      const job = await api.generateDrafts({
        lead_ids: selectedDraftLeads.map((lead) => Number(lead.id)),
        sender_account_id: Number(accountId),
        channel: "AUTO",
      });
      const skipped = selected.length - selectedDraftLeads.length;
      setMessage(`Draft generation job ${job.id} is queued for ${selectedDraftLeads.length} business${selectedDraftLeads.length === 1 ? "" : "es"}${skipped ? `; ${skipped} selected business${skipped === 1 ? " was" : "es were"} skipped because it does not have a verified, usable email` : ""}. Drafts remain in Needs Review before sending.`);
      setSelected([]);
      await Promise.all([load(), loadAuxiliary()]);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally { setBusy(false); }
  };

  const discardSelected = async () => {
    const targets = leads.filter((lead) => selectedSet.has(Number(lead.id)) && lead.id != null);
    if (!targets.length) return;
    if (!window.confirm(`Discard ${targets.length} selected business${targets.length === 1 ? "" : "es"}? They will remain in the Discarded list and can be restored.`)) return;
    setBusy(true);
    setError(""); setMessage("");
    const results: PromiseSettledResult<Lead>[] = [];
    for (let index = 0; index < targets.length; index += 10) {
      const chunk = targets.slice(index, index + 10);
      results.push(...await Promise.allSettled(chunk.map((lead) => api.discardLead(Number(lead.id), {
        reason: "Unsuitable outreach",
        note: "Discarded from Business Discovery.",
      }))));
    }
    const discardedIds = new Set<number>();
    const failures: string[] = [];
    results.forEach((result, index) => {
      if (result.status === "fulfilled") discardedIds.add(Number(targets[index].id));
      else failures.push(`${targets[index].business_name || `Lead ${targets[index].id}`}: ${result.reason instanceof ApiError ? result.reason.message : String(result.reason)}`);
    });
    setSelected((current) => current.filter((id) => !discardedIds.has(id)));
    if (discardedIds.size) setMessage(`${discardedIds.size} business${discardedIds.size === 1 ? " was" : "es were"} moved to the Discarded list and can be restored.`);
    if (failures.length) setError(failures.join(" · "));
    setBusy(false);
    if (page === 0) await load();
    else setPage(0);
  };

  const label = SECTIONS.find((item) => item.id === section)?.label || SECTIONS[0].label;
  const refresh = () => {
    void loadAuxiliary();
    if (page !== 0) setPage(0);
    else void load();
  };

  const startCampaign = async () => {
    if (busy) return;
    setError(""); setMessage("");
    if (!selectedCampaignLeads.length) return setError("Select at least one business with a verified email that is eligible for outreach.");
    if (selectedCampaignLeads.length > 100) return setError("Select at most 100 eligible businesses for one campaign.");
    setBusy(true);
    setValidatingSelection(true);
    try {
      const selection = await api.validateDiscoveryCampaignSelection(selectedCampaignLeads.map((lead) => Number(lead.id)));
      if (selection.rejected.length) {
        setError(selection.rejected.map((item) => `${item.business_name}: ${item.reason}`).join(" "));
        return;
      }
      if (!selection.leads.length) {
        setError("No email-eligible businesses were returned. Please refresh the leads and try again.");
        return;
      }
      setCampaignLeads(selection.leads);
      setCampaignLeadIds(selection.leads.map((lead) => Number(lead.id)));
      setCampaignSearchCriteria(selection.search_criteria || null);
      startCampaignSession(selection.leads.map((lead) => Number(lead.id)), selection.search_criteria || null);
      setCampaignStep(true);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
      setValidatingSelection(false);
    }
  };

  if (campaignStep) {
    return <CampaignSetupView
      leads={campaignLeads}
      initialLeadIds={campaignLeadIds}
      searchCriteria={campaignSearchCriteria}
      onBack={() => { clearCampaignSession(); setCampaignStep(false); router.replace("/discovery", { scroll: false }); }}
    />;
  }

  return <>
    <PageHeader title="Prospects" description="Eligible businesses, grouped by website status." />
    {error && <Alert tone="error" title="Action unavailable">{error}</Alert>}
    {message && <Alert tone="info">{message}</Alert>}
    <div className="my-5 grid gap-3 sm:grid-cols-2">
      {SECTIONS.map((item) => <button key={item.id} type="button" onClick={() => { setSection(item.id); setPage(0); setSelected([]); setMessage(""); }} className={`rounded-xl border p-4 text-left ${section === item.id ? "border-brand-600 bg-brand-50" : "border-slate-200 bg-white"}`}>
        <span className="block font-semibold text-slate-900">{item.label}</span>
        <span className="mt-1 block text-xs text-slate-500"><span className="font-semibold tabular-nums text-slate-700">{counts[item.id] ?? 0}</span> · {item.desc}</span>
      </button>)}
    </div>
    <Card title={label}>
      {auxiliaryError && <div className="mb-3"><Alert tone="warning">{auxiliaryError}</Alert></div>}
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <Field label="Search businesses" htmlFor="discovery-query"><input id="discovery-query" className={inputCls} value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Name, email, phone or location" /></Field>
        <Button variant="secondary" onClick={refresh} loading={loadingLeads} disabled={busy}>Refresh</Button>
        <span className="text-sm text-slate-500">{debouncedQuery ? `${total} matching businesses` : `${counts[section] ?? 0} in this section`}</span>
      </div>
      {validatingSelection && <div className="mb-4"><Alert tone="info" title="Validating campaign selection">Please wait while the selected businesses are checked.</Alert></div>}
      {selected.length > 0 && <div className="mb-4 flex flex-wrap items-end gap-3 rounded-lg bg-slate-50 p-3">
        <span className="text-sm text-slate-600">{selectedDraftLeads.length} of {selected.length} selected businesses are eligible for reviewable email drafts.</span>
        <Field label="Sending account (required)" htmlFor="discovery-account"><select id="discovery-account" className={inputCls} value={accountId} onChange={(event) => setAccountId(event.target.value)}><option value="">Choose account</option>{accounts.map((account: any) => <option key={account.id} value={account.id}>{account.label} — {account.from_name} &lt;{account.from_email}&gt;</option>)}</select></Field>
      </div>}
            {section === "DISCARDED_NO_WEBSITE_EMAIL" && <p className="mb-3 text-xs text-slate-500">Unreachable or unknown websites stay here until confirmed; they are never treated as "no website".</p>}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[1320px] text-left text-sm">
          <thead><tr className="border-b border-slate-200 bg-slate-50 text-xs text-slate-500">
            <th className="p-2"><label className="flex items-center gap-1"><input type="checkbox" checked={allLoadedSelected} onChange={toggleAll} aria-label="Select all loaded businesses" /></label></th>
            <th className="p-2 font-medium">Business</th><th className="p-2 font-medium">Email</th><th className="p-2 font-medium">Phone</th>
            <th className="p-2 font-medium">Location</th><th className="p-2 font-medium">Website</th><th className="p-2 font-medium">Source · eligibility</th><th className="p-2 font-medium">Draft</th><th className="p-2 font-medium">Research</th>
          </tr></thead>
          <tbody>{leads.map((lead) => {
            const draft = draftsByLead.get(Number(lead.id));
            const website = String(lead.website || "").trim();
            const location = locationText(lead);
            const sources = textList(lead.sources).length ? textList(lead.sources) : textList(lead.source);
            const foundOn = emailSource(lead);
            return <tr key={lead.id} className="border-b border-slate-100 align-top hover:bg-slate-50">
              <td className="p-2"><input type="checkbox" checked={selectedSet.has(Number(lead.id))} onChange={() => toggle(Number(lead.id))} aria-label={`Select ${lead.business_name}`} /></td>
              <td className="p-2">
                <div className="font-medium text-slate-900">{lead.business_name || "Unavailable"}</div>
                {lead.industry && <div className="mt-1 text-xs text-slate-600">{lead.industry}</div>}
                {lead.description && <div className="mt-1 max-w-sm whitespace-normal text-xs text-slate-500">{lead.description}</div>}
                {(lead.contact_name || lead.job_title || lead.linkedin_url) && <div className="mt-1 text-xs text-slate-500">{[lead.contact_name, lead.job_title, lead.linkedin_url].filter(Boolean).join(" · ")}</div>}
              </td>
              <td className="p-2">{lead.email || "—"}{lead.email && <div className="mt-1 text-xs text-slate-500">{emailStatusLabel(lead.email_status)}</div>}{foundOn && <div className="mt-0.5 text-xs text-slate-500">Found on: {foundOn}</div>}</td>
              <td className="p-2">{lead.phone || "—"}</td>
              <td className="p-2 whitespace-normal">{location || "Unavailable"}</td>
              <td className="p-2">
                {lead.has_website && website
                  ? <><a className="break-all text-brand-700 underline hover:text-brand-900" href={websiteHref(website)} target="_blank" rel="noreferrer">{website}</a><div className="mt-1 text-xs text-slate-500">{websiteStatusLabel(lead.website_status)}</div></>
                  : <><span className="font-medium text-slate-600">No valid website URL saved</span>{website && <div className="mt-1 break-all text-xs text-amber-700">Invalid saved URL: {website}</div>}<div className="mt-1 text-xs text-slate-500">{websiteStatusLabel(lead.website_status)}</div></>}
              </td>
              <td className="p-2">{sources.length ? sources.join(", ") : "—"}<div className="mt-1 text-xs text-slate-500">{SECTIONS.find((item) => item.id === lead.website_email_section)?.label || "Unclassified"}</div>{lead.eligibility_reason && <div className="mt-1 max-w-xs whitespace-normal text-xs text-amber-700">{lead.eligibility_reason}</div>}</td>
              <td className="p-2">{draft ? <Link href={`/drafts?status=all&id=${draft.id}`} aria-label={`Open draft for ${lead.business_name}`}><Badge value={draft.status} /></Link> : "—"}</td>
              <td className="p-2">
                {(lead.has_website ? Boolean(website) : canAnalyzeDirectoryLead(lead)) && (
                  <Button variant="secondary" onClick={() => void analyzeDirectoryLead(lead)} loading={analyzingLeadId === Number(lead.id)} disabled={analyzingLeadId !== null || busy}>{businessIntelligence(lead)?.workflow === "business_research_intelligence" ? "Analyze again" : "Analyze business"}</Button>
                )}
                {businessIntelligence(lead)?.workflow === "business_research_intelligence" && (
                  <div className="mt-1"><Link className="text-brand-700 underline" href={`/website-outreach?leadId=${lead.id}`}>View analysis ({String(businessIntelligence(lead)?.status || "saved")})</Link></div>
                )}
              </td>
            </tr>
          })}</tbody>
        </table>
        {!leads.length && !loadingLeads && <p className="p-8 text-center text-slate-500">No matching businesses in this section.</p>}
        {!leads.length && loadingLeads && <p className="p-8 text-center text-slate-500">Loading businesses…</p>}
      </div>
      {leads.length > 0 && leads.length < total && <div className="mt-4 flex justify-center"><Button variant="secondary" onClick={() => setPage((current) => current + 1)} loading={loadingLeads}>Load more businesses ({leads.length} of {total})</Button></div>}
      {selected.length > 0 && <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3">
        <span className="text-sm text-slate-700">{selected.length} business{selected.length === 1 ? "" : "es"} selected · {selectedDraftLeads.length} eligible for drafts · {selectedCampaignLeads.length} eligible for campaign setup</span>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" onClick={() => void generateSelected()} loading={busy && !validatingSelection} disabled={busy || !selectedDraftLeads.length || !accountId}>Generate drafts ({selectedDraftLeads.length} eligible)</Button>
          <Button onClick={() => void startCampaign()} loading={validatingSelection} disabled={!selectedCampaignLeads.length || busy}>Set up campaign ({selectedCampaignLeads.length} eligible)</Button>
          <Button variant="danger" onClick={() => void discardSelected()} loading={busy}>Discard selected</Button>
          <Button variant="ghost" onClick={() => setSelected([])} disabled={busy}>Clear selection</Button>
        </div>
      </div>}
    </Card>
  </>;
}
