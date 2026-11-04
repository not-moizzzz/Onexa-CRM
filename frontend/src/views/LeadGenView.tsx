"use client";

import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import Link from "next/link";
import { DataTable } from "@/components/DataTable";
import type { Column } from "@/components/DataTable";
import { ExportControls } from "@/components/ExportControls";
import { LeadDrawer } from "@/components/leads";
import { RecentQualifiedLeads } from "@/components/recent-qualified";
import BusinessDiscoveryMap from "@/components/business-discovery-map";
import { Alert, Button, Card, Field, inputCls, Metric, PageHeader, ProgressBar, ScoreBar, Stepper } from "@/components/ui";
import { useAppState, useJob } from "@/lib/app-state";
import { api, ApiError } from "@/lib/api";
import type { FindQualifyResult, Job, Lead } from "@/lib/types";
import CampaignSetupView from "./CampaignSetupView";

const WORKFLOW_STEPS = ["Find & Qualify", "Set Up Campaign", "Write Emails"];

const STATUS_LABEL: Record<string, string> = {
  QUALIFIED: "Qualified",
  REJECTED: "Unqualified",
  REVIEW: "Needs Review",
};

const STATUS_CLS: Record<string, string> = {
  QUALIFIED: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  REJECTED: "bg-rose-50 text-rose-700 ring-rose-600/20",
  REVIEW: "bg-amber-50 text-amber-700 ring-amber-600/20",
};

function StatusPill({ status }: { status: string | null | undefined }) {
  const key = String(status || "").toUpperCase();
  const label = STATUS_LABEL[key] || (key ? key : "—");
  const cls = STATUS_CLS[key] || "bg-slate-50 text-slate-600 ring-slate-500/20";
  return (
    <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-semibold ring-1 ring-inset ${cls}`}>
      {label}
    </span>
  );
}

function location(l: Lead) {
  const parts = [l.city, l.state].filter(Boolean);
  const text = parts.join(", ");
  if (text && l.zip_code) return `${text} ${l.zip_code}`;
  return text || l.zip_code || l.address || "—";
}

const columns: Column<Lead>[] = [
  {
    key: "business_name",
    header: "Business Name",
    render: (l) => <span className="font-medium text-slate-900">{l.business_name || "—"}</span>,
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
      ) : (
        <span className="text-slate-400">—</span>
      ),
  },
  {
    key: "email",
    header: "Email",
    render: (l) => (l.email ? <span className="break-all">{l.email}</span> : <span className="text-slate-400">—</span>),
  },
  {
    key: "phone",
    header: "Phone",
    render: (l) => (l.phone ? <span className="whitespace-nowrap">{l.phone}</span> : <span className="text-slate-400">—</span>),
  },
  {
    key: "location",
    header: "Location",
    render: (l) => <span className="text-slate-700">{location(l)}</span>,
    value: (l) => location(l),
  },
  {
    key: "lead_score",
    header: "Lead Score",
    render: (l) => <ScoreBar score={l.lead_score} />,
    value: (l) => Number(l.lead_score || 0),
  },
  {
    key: "lead_status",
    header: "Qualification Status",
    render: (l) => <StatusPill status={l.lead_status} />,
    value: (l) => STATUS_LABEL[String(l.lead_status || "").toUpperCase()] || "",
  },
];

export default function LeadGenView() {
  const { criteria, setCriteria, refreshStats, bumpData, jobIds, setJobId } = useAppState();
  const [states, setStates] = useState<string[]>([]);
  const [provinces, setProvinces] = useState<Array<{ name: string; code: string }>>([]);
  const [emirates, setEmirates] = useState<Array<{ name: string; code: string }>>([]);
  const [pakistanRegions, setPakistanRegions] = useState<Array<{ name: string; code: string }>>([]);
  const [counties, setCounties] = useState<string[]>([]);
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);
  const [startError, setStartError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [detail, setDetail] = useState<Lead | null>(null);
  const [filtersOpen, setFiltersOpen] = useState(true);
  const [pastLeadsOpen, setPastLeadsOpen] = useState(false);
  const [newlyQualifiedIds, setNewlyQualifiedIds] = useState<Set<number>>(() => new Set());
  const previousStatuses = useRef<Map<number, string>>(new Map());
  // Step 2/3 live in this same view so the search form, the run and its
  // results stay mounted (and therefore preserved) when the user goes back.
  const [step, setStep] = useState<"search" | "campaign">("search");
  // Leads handed to the campaign step. Normally the qualified leads from the
  // current run; when started from Recent Qualified Leads it is that one lead.
  const [campaignLeads, setCampaignLeads] = useState<Lead[]>([]);
  const [campaignLeadIds, setCampaignLeadIds] = useState<number[] | undefined>(undefined);
  const [campaignSearchCriteria, setCampaignSearchCriteria] = useState<{ keyword: string; state: string; county: string } | null>(null);

  useEffect(() => {
    api
      .states()
      .then((r) => {
        setStates(r.states);
        if (r.error) setLoadErr(r.error);
      })
      .catch((e) => setLoadErr(e instanceof ApiError ? e.message : String(e)));
  }, []);

  useEffect(() => {
    api.provinces().then((r) => setProvinces(r.provinces)).catch(() => setProvinces([]));
  }, []);

  useEffect(() => {
    api.uaeProvinces().then((r) => setEmirates(r.provinces)).catch(() => setEmirates([]));
  }, []);

  useEffect(() => {
    api.pakistanRegions().then((r) => setPakistanRegions(r.provinces)).catch(() => setPakistanRegions([]));
  }, []);

  useEffect(() => {
    if (!criteria.state) {
      setCounties([]);
      return;
    }
    api
      .counties(criteria.state)
      .then((r) => setCounties(r.counties))
      .catch((e) => setLoadErr(e instanceof ApiError ? e.message : String(e)));
  }, [criteria.state]);

  const { job, error: pollError, running } = useJob<FindQualifyResult>(
    jobIds.qualify,
    (j: Job<FindQualifyResult>) => {
      if (j.status === "succeeded") {
        const previous = previousStatuses.current;
        const newlyQualified = new Set<number>();
        for (const lead of j.result?.leads || []) {
          const id = Number(lead.id);
          const prior = previous.get(id);
          const current = String(lead.lead_status || "").toUpperCase();
          if (Number.isFinite(id) && current === "QUALIFIED" && prior !== "QUALIFIED") newlyQualified.add(id);
          if (Number.isFinite(id)) previous.set(id, current);
        }
        if (newlyQualified.size) setNewlyQualifiedIds(newlyQualified);
        refreshStats();
        bumpData();
      }
    },
    () => setJobId("qualify", undefined),
  );

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setWarning(null);
    setStartError(null);

    if (!criteria.keyword.trim()) return setWarning("Please enter a business type or keyword.");
    if (!criteria.state) return setWarning(criteria.country === "Pakistan" ? "Please select a Province / Administrative Region." : criteria.country === "Canada" || criteria.country === "United Arab Emirates" ? "Please select a Province." : "Please select a U.S. State.");
    if (!["Canada", "United Arab Emirates", "Pakistan"].includes(criteria.country) && !criteria.county) return setWarning("Please select a County.");

    setStarting(true);
    setNewlyQualifiedIds(new Set());
    previousStatuses.current = new Map((leads || []).map((lead) => [Number(lead.id), String(lead.lead_status || "").toUpperCase()]));
    try {
      const j = await api.findAndQualify({ ...criteria, limit: Number(criteria.limit) || 20 });
      setJobId("qualify", j.id);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409 && err.activeJob) {
        setStartError(`Another operation (${err.activeJob.type}) is already running. Wait for it to finish.`);
        if (err.activeJob.type === "find_qualify" || err.activeJob.type === "qualify") {
          setJobId("qualify", err.activeJob.id);
        }
      } else {
        setStartError(err instanceof ApiError ? err.message : String(err));
      }
    } finally {
      setStarting(false);
    }
  };

  const result = job?.status === "succeeded" ? job.result : null;
  const summary = result?.summary;
  const leads = result?.leads || [];
  const busy = starting || running;
  const stage = job?.progress?.message || "";
  const failed = job?.status === "failed";
  const qualifiedLeads = leads.filter((l) => l.lead_status === "QUALIFIED");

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

  const startCampaign = (leadsToUse: Lead[], initialIds?: number[], searchCriteria: typeof campaignSearchCriteria = criteria) => {
    setCampaignLeads(leadsToUse);
    setCampaignLeadIds(initialIds);
    setCampaignSearchCriteria(searchCriteria);
    setStep("campaign");
  };

  return (
    <>
      <PageHeader
        title="Google leads"
        description="Search for businesses, collect contact details, verify emails and qualify every lead in one run."
      />
      <Stepper steps={WORKFLOW_STEPS} current={1} className="mb-4" />

      <div className="mt-4 flex flex-col gap-3">
        <div className="lead-discovery-stage" data-testid="lead-discovery-stage">
          <section className={`lead-floating-panel lead-filter-panel ${filtersOpen ? "is-open" : "is-collapsed"} ${pastLeadsOpen ? "has-past-leads" : ""}`} aria-label="Search filters and recent qualified leads">
            <div className="lead-panel-heading">
              <div>
                <p className="lead-panel-eyebrow">GOOGLE LEADS</p>
                <h2 className="lead-panel-title">Find &amp; qualify businesses</h2>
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
                      placeholder="e.g. deck builder, roofer, kitchen remodel"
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
                      disabled={busy}
                    >
                      <option value="">{criteria.country === "Pakistan" ? "Select a Province / Administrative Region" : criteria.country === "Canada" || criteria.country === "United Arab Emirates" ? "Select a Province" : "Select a State"}</option>
                      {(criteria.country === "Canada" ? provinces : criteria.country === "United Arab Emirates" ? emirates : criteria.country === "Pakistan" ? pakistanRegions : states).map((entry) => {
                        const option = typeof entry === "string" ? { value: entry, label: entry } : { value: entry.name, label: `${entry.name} (${entry.code})` };
                        return <option key={option.value} value={option.value}>{option.label}</option>;
                      })}
                    </select>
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

                  <Field label="Number of leads" htmlFor="limit" hint="1–50 businesses per run">
                    <input
                      id="limit"
                      type="number"
                      min={1}
                      max={50}
                      className={inputCls}
                      value={criteria.limit}
                      onChange={(e) => setCriteria({ limit: Math.max(1, Math.min(50, Number(e.target.value) || 1)) })}
                      disabled={busy}
                    />
                  </Field>

                  {warning && <div className="lead-form-alert"><Alert tone="warning">{warning}</Alert></div>}
                  {startError && <div className="lead-form-alert"><Alert tone="error">{startError}</Alert></div>}

                  <Button type="submit" className="w-full" loading={busy} data-testid="find-qualify-button">
                    {busy ? "Working…" : "Find & Qualify Leads"}
                  </Button>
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
                <span className="text-xs tabular-nums text-slate-300">{job?.progress?.total ? `${job.progress.current}/${job.progress.total}` : ""}</span>
              </div>
              <div className="mt-2"><ProgressBar current={job?.progress?.current || 0} total={job?.progress?.total || 0} /></div>
              <p className="mt-2 text-xs text-slate-300">Websites are scraped and emails verified; the run continues on the server.</p>
            </>}
            {failed && <Alert tone="error" title="The run failed">{job?.error || "Unknown error."}</Alert>}
            {pollError && <Alert tone="error">{pollError}</Alert>}
            {summary && <div className="grid grid-cols-2 gap-2 sm:grid-cols-4" data-testid="run-summary">
              <div><small>Found</small><strong>{summary.businesses_found}</strong></div>
              <div><small>Qualified</small><strong>{summary.qualified}</strong></div>
              <div><small>Valid emails</small><strong>{summary.valid_emails}</strong></div>
              <div><small>No email</small><strong>{summary.no_email}</strong></div>
            </div>}
          </div>
          <div className="lead-map-layer">
            {(busy || result) ? (
              <BusinessDiscoveryMap
                leads={leads}
                keyword={criteria.keyword}
                location={[criteria.city, criteria.county, criteria.state, criteria.country].filter(Boolean).join(", ")}
                busy={busy}
                newlyQualifiedIds={newlyQualifiedIds}
                onSelectLead={setDetail}
              />
            ) : <div className="lead-map-empty">Run a search to explore businesses on the map.</div>}
          </div>
        </div>

        <div className="min-w-0 space-y-4">

          {summary && summary.qualified > 0 && (
            <div data-testid="next-step-card">
              <Card>
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div className="min-w-0">
                    <p className="text-sm font-semibold text-brand-900">
                      {summary.qualified} qualified lead{summary.qualified === 1 ? "" : "s"} ready
                    </p>
                    <p className="mt-0.5 text-sm text-slate-600">
                      {summary.sendable > 0 ? (
                        <>
                          <strong>{summary.sendable}</strong> of them {summary.sendable === 1 ? "has" : "have"} a valid
                          email and can receive a campaign.
                        </>
                      ) : (
                        <>
                          None has a valid email yet, so a campaign would have no recipients. Leads need a VALID email
                          to be sendable.
                        </>
                      )}
                    </p>
                  </div>
                  <Button
                    onClick={() => startCampaign(qualifiedLeads, undefined, {
                      keyword: String(job?.params?.keyword || criteria.keyword),
                      state: String(job?.params?.state || criteria.state),
                      county: String(job?.params?.county || criteria.county),
                    })}
                    disabled={summary.sendable === 0}
                    data-testid="create-campaign"
                  >
                    Create Campaign →
                  </Button>
                </div>
              </Card>
            </div>
          )}

          {summary && summary.qualified > 0 && (
            <div className="-mt-2 flex justify-end">
              <Link href="/#qualified-leads-section" className="text-sm font-semibold text-brand-700 hover:underline" data-testid="view-qualified-leads">
                View Qualified Leads →
              </Link>
            </div>
          )}

          {result && (
            <Card
              title="Results"
              description={
                result.ai_enabled
                  ? "Every business from this run, with its score and qualification status."
                  : "Every business from this run. AI qualification was skipped (no Gemini key); scoring still ran."
              }
              actions={
                <ExportControls
                  defaultScope="qualified"
                  selectedIds={leads.map((l) => Number(l.id)).filter((n) => Number.isFinite(n))}
                  compact
                />
              }
            >
              <DataTable
                testId="leadgen-results"
                columns={columns}
                rows={leads}
                rowKey={(l, i) => `${l.id ?? l.business_name}-${i}`}
                onRowClick={setDetail}
                initialSort={{ key: "lead_score", dir: "desc" }}
                searchable
                searchPlaceholder="Search results…"
                emptyMessage="No businesses were found for this search. Try a broader keyword or another county."
              />
            </Card>
          )}

          {!job && !pollError && (
            <Card>
              <p className="text-sm text-slate-500">
                Choose a business type and location, then press <strong>Find &amp; Qualify Leads</strong>. The run
                searches for businesses, collects contact details, verifies email addresses and qualifies each lead.
              </p>
            </Card>
          )}
        </div>
      </div>

      <LeadDrawer lead={detail} onClose={() => setDetail(null)} />
    </>
  );
}
