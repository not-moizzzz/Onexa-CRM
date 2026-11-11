"use client";

import { useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";
import { DataTable } from "@/components/DataTable";
import type { Column } from "@/components/DataTable";
import { ExportControls } from "@/components/ExportControls";
import { LeadDrawer } from "@/components/leads";
import { RecentQualifiedLeads } from "@/components/recent-qualified";
import BusinessDiscoveryMap from "@/components/business-discovery-map";
import { Alert, Button, Card, Field, inputCls, PageHeader, ProgressBar, Stepper } from "@/components/ui";
import { useAppState, useJob } from "@/lib/app-state";
import { api, ApiError } from "@/lib/api";
import type { DiscoveryResult, DiscoverySummary, Job, Lead, ProviderReport, QualifyResult } from "@/lib/types";
import CampaignSetupView from "./CampaignSetupView";

const WORKFLOW_STEPS = ["Find Businesses", "Select Leads", "Review Emails"];
const SOURCE_ORDER = ["Foursquare", "OpenStreetMap", "Overture Maps"];

const PROVIDER_STATUS: Record<string, { label: string; cls: string }> = {
  success: { label: "Completed", cls: "bg-emerald-50 text-emerald-700 ring-emerald-600/20" },
  partial: { label: "Partial", cls: "bg-amber-50 text-amber-700 ring-amber-600/20" },
  failed: { label: "Failed", cls: "bg-rose-50 text-rose-700 ring-rose-600/20" },
  not_configured: { label: "Not configured", cls: "bg-slate-50 text-slate-600 ring-slate-500/20" },
  running: { label: "Searching…", cls: "bg-sky-50 text-sky-700 ring-sky-600/20" },
};

function Pill({ children, cls }: { children: React.ReactNode; cls: string }) {
  return (
    <span className={`inline-flex items-center whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-semibold ring-1 ring-inset ${cls}`}>
      {children}
    </span>
  );
}

function location(l: Lead) {
  const parts = [l.city, l.state].filter(Boolean);
  const text = parts.join(", ");
  if (text && l.zip_code) return `${text} ${l.zip_code}`;
  return text || l.zip_code || l.address || "—";
}

function shortDate(value?: string) {
  if (!value) return "";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? value.slice(0, 10) : d.toLocaleDateString();
}

/** Informational history badges. They never hide a business. */
function HistoryBadges({ l }: { l: Lead }) {
  const status = String(l.lead_status || "").toUpperCase();
  const badges: React.ReactNode[] = [];
  if (l.previously_contacted) {
    badges.push(<Pill key="c" cls="bg-violet-50 text-violet-700 ring-violet-600/20">Previously contacted{l.last_contacted_at ? ` · ${shortDate(l.last_contacted_at)}` : ""}</Pill>);
  }
  if (l.campaigns && l.campaigns.length) {
    badges.push(<Pill key="m" cls="bg-sky-50 text-sky-700 ring-sky-600/20">In campaign</Pill>);
  }
  if (l.previously_discovered) {
    badges.push(<Pill key="p" cls="bg-slate-50 text-slate-600 ring-slate-500/20">Previously found</Pill>);
  }
  if (status === "DISCARDED") {
    badges.push(<Pill key="d" cls="bg-slate-50 text-slate-500 ring-slate-500/20">Discarded in CRM</Pill>);
  }
  return badges.length ? <div className="flex flex-wrap gap-1">{badges}</div> : <span className="text-slate-400">New</span>;
}

const dash = <span className="text-slate-400">—</span>;

const columns: Column<Lead>[] = [
  {
    key: "business_name",
    header: "Business",
    render: (l) => (
      <div className="min-w-0">
        <span className="font-medium text-slate-900">{l.business_name || "—"}</span>
        {l.industry && <div className="text-xs text-slate-500">{l.industry}</div>}
      </div>
    ),
  },
  {
    key: "address",
    header: "Address",
    render: (l) => <span className="text-slate-700">{l.address || location(l)}</span>,
    value: (l) => l.address || location(l),
  },
  {
    key: "phone",
    header: "Phone",
    render: (l) => (l.phone ? <span className="whitespace-nowrap">{l.phone}</span> : dash),
  },
  {
    key: "website",
    header: "Website",
    render: (l) =>
      l.website ? (
        <a
          href={/^https?:\/\//i.test(l.website) ? l.website : `https://${l.website}`}
          target="_blank"
          rel="noreferrer"
          className="break-all text-brand-700 hover:underline"
          onClick={(e) => e.stopPropagation()}
        >
          {l.website.replace(/^https?:\/\//i, "").replace(/\/$/, "")}
        </a>
      ) : dash,
  },
  {
    key: "email",
    header: "Email",
    render: (l) => (l.email ? <span className="break-all">{l.email}</span> : dash),
  },
  {
    key: "sources",
    header: "Sources",
    render: (l) => (
      <div className="flex flex-wrap gap-1">
        {(l.sources && l.sources.length ? l.sources : [l.source]).filter(Boolean).map((s) => (
          <Pill key={s} cls="bg-white text-slate-700 ring-slate-300">{s}</Pill>
        ))}
      </div>
    ),
    value: (l) => (l.sources || [l.source]).join(", "),
  },
  {
    key: "history",
    header: "History",
    render: (l) => <HistoryBadges l={l} />,
    value: (l) => (l.previously_contacted ? "contacted" : l.previously_discovered ? "previously found" : "new"),
  },
];

function ProviderCard({ name, report, pendingCount }: { name: string; report?: ProviderReport; pendingCount?: number }) {
  const status = report?.status || (pendingCount !== undefined ? "running" : "not_configured");
  const meta = PROVIDER_STATUS[status] || PROVIDER_STATUS.failed;
  return (
    <div className="rounded-lg border border-slate-200 p-3" data-testid={`provider-${name}`}>
      <div className="flex items-center justify-between gap-2">
        <p className="text-sm font-semibold text-slate-900">{name}</p>
        <Pill cls={meta.cls}>{meta.label}</Pill>
      </div>
      {report ? (
        status === "not_configured" ? (
          <p className="mt-2 text-xs text-slate-500">{report.note || "Not configured."}</p>
        ) : (
          <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-xs text-slate-600">
            <dt>Records retrieved</dt><dd className="text-right tabular-nums">{report.returned}</dd>
            <dt>In final results</dt><dd className="text-right tabular-nums">{report.in_results}</dd>
            <dt>Found only here</dt><dd className="text-right tabular-nums">{report.unique_contributed}</dd>
            <dt>Areas searched</dt><dd className="text-right tabular-nums">{report.regions_searched}{report.regions_not_searched ? ` (+${report.regions_not_searched} skipped)` : ""}</dd>
            <dt>Time</dt><dd className="text-right tabular-nums">{report.seconds}s</dd>
          </dl>
        )
      ) : (
        <p className="mt-2 text-xs text-slate-500">{pendingCount ? `${pendingCount} found so far` : "Searching…"}</p>
      )}
      {report && report.errors.length > 0 && (
        <p className="mt-2 text-xs text-amber-700">{report.errors.slice(0, 2).join(" · ")}</p>
      )}
    </div>
  );
}

function DiscoveryReport({ summary }: { summary: DiscoverySummary }) {
  const names = SOURCE_ORDER.filter((n) => summary.providers[n]).concat(Object.keys(summary.providers).filter((n) => !SOURCE_ORDER.includes(n)));
  const area = summary.area;
  return (
    <Card title="Sources" description="What each source returned for this search.">
      <div className="grid gap-3 sm:grid-cols-3">
        {names.map((n) => <ProviderCard key={n} name={n} report={summary.providers[n]} />)}
      </div>
      <div className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-sm text-slate-700" data-testid="discovery-totals">
        <span><strong>{summary.displayed}</strong> unique businesses</span>
        <span>{summary.raw_total} records from all sources</span>
        <span>{summary.duplicates} duplicates merged</span>
        {summary.previously_discovered > 0 && <span>{summary.previously_discovered} found in earlier searches (included)</span>}
        {summary.outside_boundary > 0 && <span>{summary.outside_boundary} outside the selected area left out</span>}
        {summary.max_results && <span>Limited to {summary.max_results}</span>}
      </div>
      {area && (
        <p className="mt-2 text-xs text-slate-500">
          Area: {area.matched_name || area.label} ·{" "}
          {area.precision === "polygon" ? "exact boundary" : area.precision === "approximate" ? "approximate area" : area.precision === "bbox" ? "rectangular area" : "text location only"}
          {area.note ? ` · ${area.note}` : ""}
        </p>
      )}
      {summary.partial && (
        <div className="mt-3"><Alert tone="warning">Some sources returned partial results or failed; the results from the others are shown.</Alert></div>
      )}
    </Card>
  );
}

export default function LeadGenView() {
  const { criteria, setCriteria, refreshStats, bumpData, jobIds, setJobId } = useAppState();
  const [regions, setRegions] = useState<Array<{ name: string; code?: string }>>([]);
  const [regionsLoading, setRegionsLoading] = useState(false);
  const [regionsError, setRegionsError] = useState<string | null>(null);
  const [regionsRetry, setRegionsRetry] = useState(0);
  const [counties, setCounties] = useState<string[]>([]);
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);
  const [startError, setStartError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [detail, setDetail] = useState<Lead | null>(null);
  const [selectedOutreach, setSelectedOutreach] = useState<number[]>([]);
  const [filtersOpen, setFiltersOpen] = useState(true);
  const [pastLeadsOpen, setPastLeadsOpen] = useState(false);
  // Step 2/3 live in this same view so the search form, the run and its
  // results stay mounted (and therefore preserved) when the user goes back.
  const [step, setStep] = useState<"search" | "campaign">("search");
  // Leads handed to the campaign step (after the separate outreach-preparation
  // step, or one lead picked from Recent Qualified Leads).
  const [campaignLeads, setCampaignLeads] = useState<Lead[]>([]);
  const [campaignLeadIds, setCampaignLeadIds] = useState<number[] | undefined>(undefined);
  const [campaignSearchCriteria, setCampaignSearchCriteria] = useState<{ keyword: string; state: string; county: string } | null>(null);

  useEffect(() => {
    let active = true;
    setCriteria({ state: "", county: "", province: "", emirate: "", administrative_region: "", district: "" });
    setRegions([]);
    setRegionsError(null);
    setRegionsLoading(true);
    api.regions(criteria.country)
      .then((response) => {
        if (!active) return;
        setRegions(response.regions || []);
        if (response.error) setRegionsError(response.error);
      })
      .catch((error) => {
        if (!active) return;
        setRegions([]);
        setRegionsError(error instanceof ApiError ? error.message : String(error));
      })
      .finally(() => { if (active) setRegionsLoading(false); });
    return () => { active = false; };
  }, [criteria.country, regionsRetry, setCriteria]);

  useEffect(() => {
    let active = true;
    if (!criteria.state) {
      setCounties([]);
      setLoadErr(null);
      return () => { active = false; };
    }
    setCounties([]);
    setLoadErr(null);
    api
      .counties(criteria.state)
      .then((r) => { if (active) setCounties(r.counties); })
      .catch((e) => { if (active) setLoadErr(e instanceof ApiError ? e.message : String(e)); });
    return () => { active = false; };
  }, [criteria.state]);

  const { job, error: pollError, running } = useJob<DiscoveryResult>(
    jobIds.discover,
    (j: Job<DiscoveryResult>) => {
      if (j.status === "succeeded") {
        refreshStats();
        bumpData();
      }
    },
    () => setJobId("discover", undefined),
  );

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setWarning(null);
    setStartError(null);

    if (!criteria.keyword.trim()) return setWarning("Please enter a business type or keyword.");
    if (regionsLoading) return setWarning("Wait for State / Province options to finish loading.");
    if (regionsError) return setWarning("State / Province options could not be loaded. Use Retry beside the dropdown and try again.");
    if (!criteria.state) return setWarning(criteria.country === "Pakistan" ? "Please select a Province / Administrative Region." : criteria.country === "Canada" || criteria.country === "United Arab Emirates" ? "Please select a Province." : "Please select a U.S. State.");
    if (!["Canada", "United Arab Emirates", "Pakistan"].includes(criteria.country) && !criteria.county) return setWarning("Please select a County.");

    setStarting(true);
    try {
      const j = await api.discoverBusinesses({
        ...criteria,
        limit: criteria.quantity_enabled ? Number(criteria.limit) || null : null,
        quantity_enabled: Boolean(criteria.quantity_enabled),
      });
      setJobId("discover", j.id);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409 && err.activeJob) {
        setStartError(`Another operation (${err.activeJob.type}) is already running. Wait for it to finish.`);
        if (err.activeJob.type === "search") setJobId("discover", err.activeJob.id);
      } else {
        setStartError(err instanceof ApiError ? err.message : String(err));
      }
    } finally {
      setStarting(false);
    }
  };

  const result = job?.status === "succeeded" ? job.result : null;
  const summary = result?.provider_summary;
  const partial = running ? job?.partial : null;
  const leads = useMemo(() => result?.leads || partial?.leads || [], [result, partial]);
  const categoryCounts = useMemo(() => ({
    WEBSITE: leads.filter((lead) => lead.business_lead_type === "WEBSITE").length,
    EMAIL: leads.filter((lead) => lead.business_lead_type === "EMAIL").length,
    CONTACT: leads.filter((lead) => lead.business_lead_type === "CONTACT").length,
    DISCARDED: leads.filter((lead) => lead.business_lead_type === "DISCARDED").length,
  }), [leads]);
  const emailEligible = useMemo(() => leads.filter((lead) => ["WEBSITE", "EMAIL"].includes(String(lead.business_lead_type))), [leads]);
  const selectedEmailLeads = emailEligible.filter((lead) => lead.id != null && selectedOutreach.includes(Number(lead.id)));
  const busy = starting || running;
  const stage = job?.progress?.message || "";
  const failed = job?.status === "failed";

  const startCampaign = (leadsToUse: Lead[], initialIds?: number[], searchCriteria: typeof campaignSearchCriteria = criteria) => {
    setCampaignLeads(leadsToUse);
    setCampaignLeadIds(initialIds);
    setCampaignSearchCriteria(searchCriteria);
    setStep("campaign");
  };

  const startDiscoveryCampaign = async () => {
    setStartError(null);
    const ids = selectedOutreach.filter(Number.isFinite);
    if (!ids.length) return setStartError("Select at least one Website Lead or Email Lead.");
    try {
      const selection = await api.validateDiscoveryCampaignSelection(ids);
      if (selection.rejected.length) setStartError(selection.rejected.map((item) => `${item.business_name}: ${item.reason}`).join(" "));
      if (!selection.leads.length) return;
      const chosen = selection.leads;
      startCampaign(chosen, chosen.map((lead) => Number(lead.id)), {
        keyword: criteria.keyword, state: criteria.state, county: criteria.county,
      });
    } catch (error) {
      setStartError(error instanceof ApiError ? error.message : String(error));
    }
  };

  // Step 2: campaign setup + email writing, inside the same workflow.
  if (step === "campaign") {
    return (
      <CampaignSetupView
        key={job?.id}
        leads={campaignLeads}
        initialLeadIds={campaignLeadIds}
        searchCriteria={campaignSearchCriteria}
        onBack={() => setStep("search")}
      />
    );
  }

  return (
    <>
      <PageHeader
        title="Google leads"
        description="Find businesses from Foursquare, OpenStreetMap and Overture Maps in one search. Every matching business is shown — nothing is qualified or filtered out."
      />
      <Stepper steps={WORKFLOW_STEPS} current={1} className="mb-4" />

      <div className="mt-4 flex flex-col gap-3">
        <div className="lead-discovery-stage" data-testid="lead-discovery-stage">
          <section className={`lead-floating-panel lead-filter-panel ${filtersOpen ? "is-open" : "is-collapsed"} ${pastLeadsOpen ? "has-past-leads" : ""}`} aria-label="Search filters and recent qualified leads">
            <div className="lead-panel-heading">
              <div>
                <p className="lead-panel-eyebrow">BUSINESS DISCOVERY</p>
                <h2 className="lead-panel-title">Find businesses</h2>
              </div>
              <button type="button" className="lead-panel-toggle" onClick={() => setFiltersOpen((open) => !open)} aria-expanded={filtersOpen} aria-controls="lead-search-form">
                {filtersOpen ? "Collapse" : "Filters"}
              </button>
            </div>
            <div className="lead-search-layout">
              <div id="lead-search-form" className="lead-filter-content" hidden={!filtersOpen}>
                {loadErr && <div className="lead-form-alert"><Alert tone="error">{loadErr}</Alert></div>}
                <form className="lead-filter-form" onSubmit={submit} noValidate>
                  <Field label="Business type" htmlFor="keyword">
                    <input
                      id="keyword"
                      className={inputCls}
                      placeholder="e.g. KFC, roofer, dentist"
                      value={criteria.keyword}
                      onChange={(e) => setCriteria({ keyword: e.target.value })}
                      autoComplete="off"
                      disabled={busy}
                    />
                  </Field>

                  <Field label="Country" htmlFor="country">
                    <select
                      id="country"
                      className={inputCls}
                      value={criteria.country}
                      onChange={(e) => setCriteria({ country: e.target.value, state: "", province: "", emirate: "", administrative_region: "", district: "", county: "" })}
                      disabled={busy}
                    >
                      <option value="United States">United States</option>
                      <option value="Canada">Canada</option>
                      <option value="United Arab Emirates">United Arab Emirates (AE)</option>
                      <option value="Pakistan">Pakistan (PK)</option>
                    </select>
                  </Field>

                  <Field label={criteria.country === "Pakistan" ? "Province / Administrative Region" : criteria.country === "Canada" || criteria.country === "United Arab Emirates" ? "Province" : "State"} htmlFor={criteria.country === "Canada" ? "province" : criteria.country === "United Arab Emirates" ? "emirate" : criteria.country === "Pakistan" ? "administrative-region" : "state"}>
                    <select
                      id={criteria.country === "Canada" ? "province" : criteria.country === "United Arab Emirates" ? "emirate" : criteria.country === "Pakistan" ? "administrative-region" : "state"}
                      className={inputCls}
                      value={criteria.state}
                      onChange={(e) => setCriteria({ state: e.target.value, province: criteria.country === "Canada" ? e.target.value : "", emirate: criteria.country === "United Arab Emirates" ? e.target.value : "", administrative_region: criteria.country === "Pakistan" ? e.target.value : "", county: "" })}
                      disabled={busy || regionsLoading || !!regionsError || regions.length === 0}
                    >
                      <option value="">{regionsLoading ? "Loading regions…" : regionsError ? "Regions unavailable" : regions.length ? criteria.country === "Pakistan" ? "Select a Province / Administrative Region" : criteria.country === "Canada" || criteria.country === "United Arab Emirates" ? "Select a Province" : "Select a State" : "No regions available"}</option>
                      {regions.map((entry) => <option key={`${entry.name}-${entry.code || ""}`} value={entry.name}>{entry.code ? `${entry.name} (${entry.code})` : entry.name}</option>)}
                    </select>
                    {regionsError && <p className="mt-1 text-xs text-rose-700">Could not load regions: {regionsError} <button type="button" className="underline" onClick={() => setRegionsRetry((n) => n + 1)}>Retry</button></p>}
                    {!regionsLoading && !regionsError && regions.length === 0 && <p className="mt-1 text-xs text-slate-500">No regions are available for this country.</p>}
                  </Field>

                  {!(["Canada", "United Arab Emirates", "Pakistan"].includes(criteria.country)) && <Field label="County" htmlFor="county">
                    <select
                      id="county"
                      className={inputCls}
                      value={criteria.county}
                      disabled={busy || !criteria.state}
                      onChange={(e) => setCriteria({ county: e.target.value })}
                    >
                      <option value="">{criteria.state ? "Select a County" : "Select a State First"}</option>
                      {counties.map((c) => <option key={c} value={c}>{c}</option>)}
                    </select>
                  </Field>}

                  <div className="lead-location-fields">
                    <Field label="City (optional)" htmlFor="city">
                      <input
                        id="city"
                        className={inputCls}
                        placeholder="e.g. Savannah"
                        value={criteria.city}
                        onChange={(e) => setCriteria({ city: e.target.value })}
                        disabled={busy}
                      />
                    </Field>
                    {criteria.country === "Pakistan" && <Field label="District / Area (optional)" htmlFor="district">
                      <input
                        id="district"
                        className={inputCls}
                        value={criteria.district || ""}
                        onChange={(e) => setCriteria({ district: e.target.value })}
                        disabled={busy}
                      />
                    </Field>}
                    <Field label={criteria.country === "Canada" || criteria.country === "Pakistan" ? "Postal code (optional)" : "ZIP (optional)"} htmlFor="zip">
                      <input
                        id="zip"
                        className={inputCls}
                        placeholder={criteria.country === "Pakistan" ? "e.g. 54000" : criteria.country === "Canada" ? "e.g. M5V 2T6" : ""}
                        value={criteria.zip_code}
                        onChange={(e) => setCriteria({ zip_code: e.target.value })}
                        disabled={busy}
                      />
                    </Field>
                  </div>

                  <div className="lead-max-results">
                    <label className="flex items-center gap-2 text-sm font-medium text-slate-700" htmlFor="limit-enabled">
                      <input
                        id="limit-enabled"
                        type="checkbox"
                        checked={Boolean(criteria.quantity_enabled)}
                        onChange={(e) => setCriteria({ quantity_enabled: e.target.checked })}
                        disabled={busy}
                      />
                      Limit the number of results (optional)
                    </label>
                    {criteria.quantity_enabled && (
                      <Field label="Maximum results" htmlFor="limit" hint="Off by default: every matching business is returned.">
                        <input
                          id="limit"
                          type="number"
                          min={1}
                          max={5000}
                          className={inputCls}
                          value={criteria.limit}
                          onChange={(e) => setCriteria({ limit: Math.max(1, Math.min(5000, Number(e.target.value) || 1)) })}
                          disabled={busy}
                        />
                      </Field>
                    )}
                  </div>

                  {warning && <div className="lead-form-alert"><Alert tone="warning">{warning}</Alert></div>}
                  {startError && <div className="lead-form-alert"><Alert tone="error">{startError}</Alert></div>}

                  <Button type="submit" className="w-full" loading={busy} data-testid="find-businesses-button">
                    {busy ? "Searching all sources…" : "Find Businesses"}
                  </Button>
                  <p className="text-xs text-slate-500">Searches Foursquare, OpenStreetMap and Overture Maps together.</p>
                </form>
              </div>
              <div className="lead-results-panel">
                <div className="lead-panel-heading lead-results-heading">
                  <div>
                    <p className="lead-panel-eyebrow">PAST CAMPAIGNS</p>
                    <h2 className="lead-panel-title">Recent qualified leads</h2>
                  </div>
                  <button type="button" className="lead-panel-toggle" onClick={() => setPastLeadsOpen((open) => !open)} aria-expanded={pastLeadsOpen} aria-controls="lead-result-content">
                    {pastLeadsOpen ? "Hide past campaigns" : "View Past Campaigns"}
                  </button>
                </div>
                <div id="lead-result-content" className="lead-result-content" hidden={!pastLeadsOpen}>
                  <div className="lead-past-leads-body">
                    <RecentQualifiedLeads
                      onWriteEmail={(selectedLeads) =>
                        startCampaign(
                          selectedLeads,
                          selectedLeads.length === 1 && selectedLeads[0].id != null ? [selectedLeads[0].id] : undefined,
                          undefined,
                        )
                      }
                    />
                  </div>
                </div>
              </div>
            </div>
          </section>

          <div className="lead-map-status" aria-live="polite">
            {busy && <>
              <div className="flex items-center justify-between gap-3">
                <p className="text-sm font-semibold" data-testid="stage-message">{stage || "Starting…"}</p>
                <span className="text-xs tabular-nums text-slate-300">{partial ? `${partial.unique_count} found so far` : ""}</span>
              </div>
              <div className="mt-2"><ProgressBar current={job?.progress?.current || 0} total={job?.progress?.total || 0} /></div>
              {partial && partial.pending.length > 0 && (
                <p className="mt-2 text-xs text-slate-300">Still searching: {partial.pending.join(", ")}. Results update as they arrive.</p>
              )}
            </>}
            {failed && <Alert tone="error" title="The search failed">{job?.error || "Unknown error."}</Alert>}
            {pollError && <Alert tone="error">{pollError}</Alert>}
            {summary && <div className="grid grid-cols-2 gap-2 sm:grid-cols-4" data-testid="run-summary">
              <div><small>Businesses</small><strong>{summary.displayed}</strong></div>
              <div><small>Duplicates merged</small><strong>{summary.duplicates}</strong></div>
              <div><small>Found before</small><strong>{summary.previously_discovered}</strong></div>
              <div><small>Sources</small><strong>{Object.values(summary.providers).filter((p) => p.status === "success" || p.status === "partial").length}/{Object.keys(summary.providers).length}</strong></div>
            </div>}
          </div>
          <div className="lead-map-layer">
            {(busy || result) ? (
              <BusinessDiscoveryMap
                leads={leads}
                keyword={criteria.keyword}
                location={[criteria.city, criteria.county, criteria.state, criteria.country].filter(Boolean).join(", ")}
                busy={busy}
                onSelectLead={setDetail}
              />
            ) : <div className="lead-map-empty">Run a search to explore businesses on the map.</div>}
          </div>
        </div>

        <div className="min-w-0 space-y-4">
          {summary && <DiscoveryReport summary={summary} />}

          {!!leads.length && <Card title="Lead categories" description="Category depends only on website reachability, usable email, and public phone.">
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              {[["WEBSITE", "Website Leads"], ["EMAIL", "Email Leads"], ["CONTACT", "Contact Leads"], ["DISCARDED", "Discarded"]].map(([key, title]) => <div key={key} className="rounded-lg border border-slate-200 p-3"><span className="text-sm font-medium">{title}</span><strong className="mt-1 block text-2xl">{categoryCounts[key as keyof typeof categoryCounts]}</strong></div>)}
            </div>
            <p className="mt-3 text-xs text-slate-500">Website reachability is checked during review preparation when available; unknown websites are not treated as invalid automatically.</p>
          </Card>}

          {busy && partial && (
            <Card title="Sources">
              <div className="grid gap-3 sm:grid-cols-3">
                {SOURCE_ORDER.filter((n) => partial.counts && n in partial.counts).map((n) => (
                  <div key={n} className="rounded-lg border border-slate-200 p-3">
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-sm font-semibold text-slate-900">{n}</p>
                      <Pill cls={(partial.pending.includes(n) ? PROVIDER_STATUS.running : PROVIDER_STATUS.success).cls}>
                        {partial.pending.includes(n) ? "Searching…" : "Finished"}
                      </Pill>
                    </div>
                    <p className="mt-2 text-xs text-slate-500">{partial.counts[n]} records so far</p>
                  </div>
                ))}
              </div>
            </Card>
          )}

          {(result || (busy && leads.length > 0)) && (
            <Card
              title={result ? `Businesses (${leads.length})` : `Businesses so far (${leads.length})`}
              description="Every business the sources returned for this search, including ones found or contacted before. Missing contact details are shown as —."
              actions={result ? (
                <ExportControls
                  defaultScope="all"
                  selectedIds={leads.map((l) => Number(l.id)).filter((n) => Number.isFinite(n))}
                  compact
                />
              ) : undefined}
            >
              <DataTable
                testId="discovery-results"
                columns={columns}
                rows={leads}
                rowKey={(l, i) => `${l.id ?? (l.provider_ids || []).join("|") ?? l.business_name}-${i}`}
                onRowClick={setDetail}
                searchable
                searchPlaceholder="Search results…"
                emptyMessage="No businesses matched this search in any source. Try a broader keyword or a larger area."
              />
            </Card>
          )}

          {result && emailEligible.length > 0 && (
            <Card>
              <div className="flex flex-wrap items-center justify-between gap-4" data-testid="outreach-card">
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-brand-900">Create an ONEXA outreach campaign</p>
                  <p className="mt-0.5 text-sm text-slate-600">
                    Select Website Leads and Email Leads. Contact Leads are not eligible for email campaigns.
                  </p>
                  <label className="mt-3 flex items-center gap-2 text-sm"><input type="checkbox" checked={emailEligible.length > 0 && emailEligible.every((lead) => selectedOutreach.includes(Number(lead.id)))} onChange={(event) => setSelectedOutreach(event.target.checked ? emailEligible.map((lead) => Number(lead.id)) : [])} />Select all email-eligible businesses</label>
                  <div className="mt-2 max-h-40 overflow-auto space-y-1">{emailEligible.map((lead) => <label key={lead.id} className="flex items-center gap-2 text-xs"><input type="checkbox" checked={selectedOutreach.includes(Number(lead.id))} onChange={(event) => setSelectedOutreach((current) => event.target.checked ? [...new Set([...current, Number(lead.id)])] : current.filter((id) => id !== Number(lead.id)))} />{lead.business_name} · {lead.business_lead_type} · {lead.email || "No email"}</label>)}</div>
                </div>
                <Button onClick={startDiscoveryCampaign} disabled={busy || !selectedEmailLeads.length} data-testid="prepare-outreach">
                  {`Set Up Campaign (${selectedEmailLeads.length})`}
                </Button>
              </div>
            </Card>
          )}

          {!job && !pollError && (
            <Card>
              <p className="text-sm text-slate-500">
                Enter a business type and location, then press <strong>Find Businesses</strong>. Foursquare,
                OpenStreetMap and Overture Maps are searched together; duplicates are merged and every matching
                business is listed — with or without a website, email or phone.
              </p>
            </Card>
          )}
        </div>
      </div>

      <LeadDrawer lead={detail} onClose={() => setDetail(null)} />
    </>
  );
}
