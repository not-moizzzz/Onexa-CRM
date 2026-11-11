"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { Lead } from "@/lib/types";
import { Alert, Button, Card, Field, inputCls, PageHeader } from "@/components/ui";

const SECTIONS = [
  { id: "WEBSITE", label: "Website Leads", desc: "Working website and verified usable email." },
  { id: "EMAIL", label: "Email Leads", desc: "No working website; verified usable email." },
  { id: "CONTACT", label: "Contact Leads", desc: "No usable email; public phone available. Reserved for a future phase." },
  { id: "DISCARDED", label: "Discarded", desc: "No usable email or public phone." },
] as const;

export default function LeadDiscoveryView() {
  const [section, setSection] = useState<string>("WEBSITE");
  const [leads, setLeads] = useState<Lead[]>([]);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [drafts, setDrafts] = useState<any[]>([]);
  const [accounts, setAccounts] = useState<any[]>([]);
  const [selected, setSelected] = useState<number[]>([]);
  const [query, setQuery] = useState("");
  const [accountId, setAccountId] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  const load = useCallback(async () => {
    try {
      const [leadData, draftData, accountData] = await Promise.all([
        api.discoveryLeads(section, query),
        section === "CONTACT" || section === "DISCARDED" ? Promise.resolve({ drafts: [], counts: {} }) : api.discoveryDrafts(section),
        api.senderAccounts(),
      ]);
      setLeads(leadData.leads);
      setCounts(leadData.counts);
      setDrafts(draftData.drafts);
      setAccounts(accountData.accounts.filter((a: any) => a.is_active));
      setError("");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  }, [section, query]);

  useEffect(() => { void load(); }, [load]);

  const draftsByLead = useMemo(() => new Map(drafts.map((d) => [Number(d.lead_id), d])), [drafts]);
  const allSelected = leads.length > 0 && leads.every((l) => selected.includes(Number(l.id)));

  const toggle = (id: number) => setSelected((curr) => curr.includes(id) ? curr.filter((x) => x !== id) : [...curr, id]);
  const toggleAll = () => setSelected((curr) => allSelected ? curr.filter((id) => !leads.some((l) => Number(l.id) === id)) : [...new Set([...curr, ...leads.map((l) => Number(l.id))])]);

  const generateSelected = async () => {
    setError(""); setMessage("");
    if (section === "CONTACT" || section === "DISCARDED") return setError("Contact and Discarded businesses are not available for email campaigns.");
    if (!accountId) return setError("Select a connected sender account before generating email drafts.");
    if (!selected.length) return setError("Select at least one business.");
    setBusy(true);
    try {
      const job = await api.generateDrafts({ lead_ids: selected, sender_account_id: Number(accountId), channel: section as "WEBSITE" | "EMAIL" });
      setMessage(`Draft generation job ${job.id} is queued. Generated drafts remain in Needs Review in the campaign workspace.`);
      setSelected([]);
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally { setBusy(false); }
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
      {(section === "WEBSITE" || section === "EMAIL") && <div className="mb-4 flex flex-wrap items-end gap-3 rounded-lg bg-slate-50 p-3">
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={allSelected} onChange={toggleAll} /> Select all visible</label>
        <span className="text-sm text-slate-600">{selected.length} selected</span>
        <Field label="Sending account (required)" htmlFor="discovery-account"><select id="discovery-account" className={inputCls} value={accountId} onChange={(e) => setAccountId(e.target.value)}><option value="">Choose account</option>{accounts.map((a) => <option key={a.id} value={a.id}>{a.label} — {a.from_name} &lt;{a.from_email}&gt;</option>)}</select></Field>
          <Button onClick={() => void generateSelected()} loading={busy} disabled={!selected.length || !accountId}>Generate drafts for review</Button>
      </div>}
      {section === "CONTACT" && <p className="mb-4 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">Contact Leads are stored separately for a future phase. No phone, SMS, WhatsApp, or other contact action is available.</p>}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[820px] text-left text-sm">
          <thead><tr className="border-b text-xs uppercase text-slate-500">{(section === "WEBSITE" || section === "EMAIL") && <th className="p-2"><input type="checkbox" checked={allSelected} onChange={toggleAll} aria-label="Select visible businesses" /></th>}<th className="p-2">Business</th><th className="p-2">Category</th><th className="p-2">Location</th><th className="p-2">Email / Phone</th><th className="p-2">Website</th><th className="p-2">Evidence</th><th className="p-2">Draft</th></tr></thead>
          <tbody>{leads.map((lead) => {
            const draft = draftsByLead.get(Number(lead.id));
            return <tr key={lead.id} className="border-b hover:bg-slate-50">{(section === "WEBSITE" || section === "EMAIL") && <td className="p-2"><input type="checkbox" checked={selected.includes(Number(lead.id))} onChange={() => toggle(Number(lead.id))} aria-label={`Select ${lead.business_name}`} /></td>}<td className="p-2 font-medium">{lead.business_name || "Unavailable"}</td><td className="p-2">{lead.business_lead_type || section}</td><td className="p-2">{[lead.city, lead.state, lead.country].filter(Boolean).join(", ") || "Unavailable"}</td><td className="p-2">{lead.email || lead.phone || "Unavailable"}</td><td className="p-2">{lead.website || "Unavailable"} · {lead.website_status || "unknown"}</td><td className="p-2">{lead.information_confidence || "LOW"} · {lead.verified_facts?.length || 0} verified</td><td className="p-2">{draft ? <Link className="text-brand-700 underline" href={`/drafts/${draft.id}`}>{draft.status}</Link> : "—"}</td></tr>;
          })}</tbody>
        </table>
        {!leads.length && <p className="p-8 text-center text-slate-500">No matching businesses in this section.</p>}
      </div>
    </Card>
  </>;
}
