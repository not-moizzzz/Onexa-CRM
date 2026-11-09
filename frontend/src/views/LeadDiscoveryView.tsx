"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { Lead } from "@/lib/types";
import { Alert, Button, Card, Field, inputCls, PageHeader } from "@/components/ui";

const SECTIONS = [
  { id: "WEBSITE", label: "Website Leads", desc: "Accessible website and usable email." },
  { id: "EMAIL", label: "Email Leads", desc: "No usable website; usable email." },
  { id: "WHATSAPP", label: "WhatsApp Leads", desc: "No usable email; phone is available. WhatsApp status is unknown." },
  { id: "NO_CONTACT", label: "Unqualified / No Contact", desc: "No usable email or phone; retained for visibility." },
] as const;

export default function LeadDiscoveryView() {
  const [section, setSection] = useState<string>("WEBSITE");
  const [leads, setLeads] = useState<Lead[]>([]);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [drafts, setDrafts] = useState<any[]>([]);
  const [whatsappDrafts, setWhatsappDrafts] = useState<any[]>([]);
  const [accounts, setAccounts] = useState<any[]>([]);
  const [selected, setSelected] = useState<number[]>([]);
  const [query, setQuery] = useState("");
  const [accountId, setAccountId] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [reviewSessionId, setReviewSessionId] = useState("");

  const load = useCallback(async () => {
    try {
      const [leadData, draftData, accountData, waData] = await Promise.all([
        api.discoveryLeads(section, query),
        section === "WHATSAPP" ? Promise.resolve({ drafts: [], counts: {} }) : api.discoveryDrafts(section),
        api.senderAccounts(),
        section === "WHATSAPP" ? api.whatsappDrafts() : Promise.resolve({ drafts: [] }),
      ]);
      setLeads(leadData.leads);
      setCounts(leadData.counts);
      setDrafts(draftData.drafts);
      setAccounts(accountData.accounts.filter((a: any) => a.is_active));
      setWhatsappDrafts(waData.drafts);
      setError("");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  }, [section, query]);

  useEffect(() => { void load(); }, [load]);

  const draftsByLead = useMemo(() => new Map(drafts.map((d) => [Number(d.lead_id), d])), [drafts]);
  const waByLead = useMemo(() => new Map(whatsappDrafts.map((d) => [Number(d.lead_id), d])), [whatsappDrafts]);
  const allSelected = leads.length > 0 && leads.every((l) => selected.includes(Number(l.id)));

  const toggle = (id: number) => setSelected((curr) => curr.includes(id) ? curr.filter((x) => x !== id) : [...curr, id]);
  const toggleAll = () => setSelected((curr) => allSelected ? curr.filter((id) => !leads.some((l) => Number(l.id) === id)) : [...new Set([...curr, ...leads.map((l) => Number(l.id))])]);

  const generateSelected = async () => {
    setError(""); setMessage("");
    if (section === "WHATSAPP") {
      setMessage("WhatsApp draft generation is available per lead below. Sending is not enabled.");
      return;
    }
    if (!accountId) return setError("Select a connected sender account before generating email drafts.");
    if (!selected.length) return setError("Select at least one business.");
    setBusy(true);
    try {
      const result = await api.generateDrafts({ lead_ids: selected, sender_account_id: Number(accountId), channel: section });
      setMessage(`Generated ${result.created_count} draft(s). Each draft is pending your review.`);
      if (result.created?.length) {
        const session = await api.startDiscoveryReview({ draft_ids: result.created, sender_account_id: Number(accountId) });
        setReviewSessionId(session.session_id);
      }
      setSelected([]);
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally { setBusy(false); }
  };

  const makeWhatsAppDraft = async (lead: Lead) => {
    const body = `Hi, I came across ${lead.business_name || "your business"} in ${lead.city || lead.state || lead.country || "your area"}. I’m with ONEXA. If you’re open to it, I’d be glad to have a brief conversation about practical ways technology might support your business. Please let me know if this is a suitable channel.`;
    try {
      await api.createWhatsAppDraft({ lead_id: Number(lead.id), body });
      setMessage("WhatsApp message draft saved for review. No message was sent; WhatsApp registration is unverified.");
      await load();
    } catch (e) { setError(e instanceof ApiError ? e.message : String(e)); }
  };

  const label = SECTIONS.find((x) => x.id === section)?.label || "Website Leads";

  return <>
    <PageHeader title="Business discovery & outreach" description="Discover businesses, review evidence, and prepare human-reviewed outreach." />
    {error && <Alert tone="error" title="Action unavailable">{error}</Alert>}
    {message && <Alert tone="info">{message}</Alert>}
    <div className="my-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      {SECTIONS.map((item) => <button key={item.id} type="button" onClick={() => { setSection(item.id); setSelected([]); setMessage(""); }} className={`rounded-xl border p-4 text-left ${section === item.id ? "border-brand-600 bg-brand-50" : "border-slate-200 bg-white"}`}>
        <span className="block font-semibold text-slate-900">{item.label}</span><span className="mt-1 block text-xs text-slate-500">{counts[item.id] ?? 0} businesses · {item.desc}</span>
      </button>)}
    </div>
    <Card title={label} description="Matching businesses remain visible regardless of search, contact, campaign, or CRM history.">
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <Field label="Search businesses" htmlFor="discovery-query"><input id="discovery-query" className={inputCls} value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Name, category, or location" /></Field>
        <Button variant="secondary" onClick={() => void load()}>Refresh</Button>
      </div>
      {section !== "NO_CONTACT" && section !== "WHATSAPP" && <div className="mb-4 flex flex-wrap items-end gap-3 rounded-lg bg-slate-50 p-3">
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={allSelected} onChange={toggleAll} /> Select all visible</label>
        <span className="text-sm text-slate-600">{selected.length} selected</span>
        <Field label="Sending account (required)" htmlFor="discovery-account"><select id="discovery-account" className={inputCls} value={accountId} onChange={(e) => setAccountId(e.target.value)}><option value="">Choose account</option>{accounts.map((a) => <option key={a.id} value={a.id}>{a.label} — {a.from_name} &lt;{a.from_email}&gt;</option>)}</select></Field>
          <Button onClick={() => void generateSelected()} loading={busy} disabled={!selected.length || !accountId}>Generate drafts for review</Button>
      </div>}
      {section === "WHATSAPP" && <p className="mb-4 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">Phone numbers are not verified as WhatsApp accounts. Drafts are prepared only; no messages can be sent from this workspace.</p>}
      {reviewSessionId && <div className="mb-4 rounded-lg border border-brand-200 bg-brand-50 p-3 text-sm"><span>Review queue created. Emails require individual approval before sending.</span> <Link className="ml-2 font-semibold underline" href={`/discovery/review/${encodeURIComponent(reviewSessionId)}`}>Open review queue</Link></div>}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[820px] text-left text-sm">
          <thead><tr className="border-b text-xs uppercase text-slate-500">{section !== "NO_CONTACT" && <th className="p-2"><input type="checkbox" checked={allSelected} onChange={toggleAll} aria-label="Select visible businesses" /></th>}<th className="p-2">Business</th><th className="p-2">Category</th><th className="p-2">Location</th><th className="p-2">Email / Phone</th><th className="p-2">Website</th><th className="p-2">Evidence</th><th className="p-2">Draft</th></tr></thead>
          <tbody>{leads.map((lead) => {
            const draft = section === "WHATSAPP" ? waByLead.get(Number(lead.id)) : draftsByLead.get(Number(lead.id));
            return <tr key={lead.id} className="border-b hover:bg-slate-50">{section !== "NO_CONTACT" && <td className="p-2"><input type="checkbox" checked={selected.includes(Number(lead.id))} onChange={() => toggle(Number(lead.id))} aria-label={`Select ${lead.business_name}`} /></td>}<td className="p-2 font-medium">{lead.business_name || "Unavailable"}</td><td className="p-2">{lead.industry || "Unavailable"}</td><td className="p-2">{[lead.city, lead.state, lead.country].filter(Boolean).join(", ") || "Unavailable"}</td><td className="p-2">{section === "WHATSAPP" ? lead.phone || "Unavailable" : lead.email || "Unavailable"}</td><td className="p-2">{lead.website || "Unavailable"}</td><td className="p-2">{lead.information_confidence || "LOW"} · {lead.verified_facts?.length || 0} verified</td><td className="p-2">{draft ? <Link className="text-brand-700 underline" href={`/drafts/${draft.id}`}>{draft.status}</Link> : section === "WHATSAPP" && lead.phone ? <Button variant="secondary" onClick={() => void makeWhatsAppDraft(lead)}>Prepare draft</Button> : "—"}</td></tr>;
          })}</tbody>
        </table>
        {!leads.length && <p className="p-8 text-center text-slate-500">No matching businesses in this section.</p>}
      </div>
    </Card>
  </>;
}
