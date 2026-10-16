"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { StatsRow } from "@/components/shell";
import { TriBar } from "@/components/brand";
import { Alert, Badge, Card, Tabs } from "@/components/ui";
import { Reveal } from "@/components/motion";
import { ExportControls } from "@/components/ExportControls";
import { ActiveSnapshotCard, QualifiedLeadsCard } from "@/components/qualified";
import { useAppState } from "@/lib/app-state";
import { api, ApiError } from "@/lib/api";
import type { CampaignSummary, CrmActive, Lead } from "@/lib/types";
import { formatDate } from "@/lib/format";

const STEPS = [
  { href: "/search", n: 1, title: "Find businesses", text: "Search by service, state, county and city.", color: "bg-brand-700" },
  { href: "/qualify", n: 2, title: "Qualify leads", text: "Read websites, match a proposal, score and AI-qualify.", color: "bg-cube-green" },
  { href: "/campaigns", n: 3, title: "Create a campaign", text: "Pick leads and one proposal; the AI writes the emails.", color: "bg-cube-yellow" },
  { href: "/campaigns", n: 4, title: "Confirm & send", text: "Check the ready emails, dry run, then send.", color: "bg-cube-red" },
];

const ONE_OFF = [
  {
    href: "/website-outreach",
    title: "Website-Based Smart Outreach",
    text: "Analyze a company's website, assess its relevance to US Archit, and generate a context-based email.",
  },
  {
    href: "/manual-email",
    title: "Manual Email Generator",
    text: "Create a general introduction to US Archit's services using the recipient's email address and any additional details you provide.",
  },
];

const STATUS_BAR: Record<string, string> = {
  QUALIFIED: "bg-cube-green",
  READY: "bg-cube-green",
  REVIEW: "bg-cube-yellow",
  REJECTED: "bg-cube-red",
  SENT: "bg-brand-600",
  NEW: "bg-brand-300",
};

export default function DashboardView() {
  const { refreshStats, config, dataVersion } = useAppState();
  const [leads, setLeads] = useState<Lead[] | null>(null);
  const [campaigns, setCampaigns] = useState<CampaignSummary[]>([]);
  const [active, setActive] = useState<CrmActive | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState("status");

  useEffect(() => {
    refreshStats();
    Promise.all([api.leads(), api.history(), api.crmActive()])
      .then(([l, h, a]) => {
        setLeads(l.leads);
        setCampaigns(h.campaigns.slice(0, 5));
        setActive(a);
        setError(null);
      })
      .catch((e) => setError(e instanceof ApiError ? e.message : String(e)));
  }, [refreshStats, dataVersion]);

  const counts: Record<string, number> = {};
  (leads || []).forEach((l) => {
    const k = l.lead_status || "NEW";
    counts[k] = (counts[k] || 0) + 1;
  });
  const total = leads?.length || 0;

  return (
    <>
      <section className="relative mb-6 overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-card">
        <TriBar className="rounded-none" />
        <div className="flex flex-col gap-6 p-6 sm:flex-row sm:items-center sm:p-8">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/cuibex-logo.png" alt="CUIBEX — Innovation. Strategy. Precision" className="h-28 w-28 shrink-0 rounded-xl object-contain sm:h-32 sm:w-32" />
          <div className="min-w-0 flex-1">
            <p className="text-xs font-semibold uppercase tracking-[0.18em] text-cube-green-dark">CUIBEX CRM</p>
            <h1 className="mt-1 text-2xl font-semibold tracking-tight text-brand-900 sm:text-[28px]">Lead Management & Email Automation</h1>
            <p className="mt-2 max-w-2xl text-sm text-slate-500">
              Find US construction businesses, qualify them with AI, and send personal, reviewed outreach for US Archit LLC.
            </p>
            <div className="mt-4 flex flex-wrap gap-2">
              <Link href="/search" className="inline-flex items-center rounded-lg bg-brand-700 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-800">
                Find businesses
              </Link>
              <Link href="/campaigns" className="inline-flex items-center rounded-lg bg-white px-4 py-2 text-sm font-semibold text-brand-800 ring-1 ring-inset ring-slate-300 transition hover:bg-brand-50">
                Campaigns
              </Link>
            </div>
          </div>
        </div>
        <div className="pointer-events-none absolute -right-16 -top-16 h-56 w-56 rounded-full bg-cube-yellow/10" aria-hidden="true" />
        <div className="pointer-events-none absolute -bottom-20 right-24 h-48 w-48 rounded-full bg-cube-green/10" aria-hidden="true" />
      </section>
      <StatsRow />

      {error && (
        <div className="mt-6">
          <Alert tone="error" title="Could not load dashboard data">
            {error}
          </Alert>
        </div>
      )}

      {config && !config.configured.foursquare && (
        <div className="mt-6">
          <Alert tone="warning" title="FOURSQUARE_API_KEY is not set">
            Business search will fail until it is added to the backend .env file.
          </Alert>
        </div>
      )}

      {/* Top priority: the output of the qualification process, first in the action area. */}
      <Reveal className="mt-6">
        <QualifiedLeadsCard leads={leads || []} loading={leads === null && !error} error={error} />
      </Reveal>

      {/* Priority 2: what is active right now. */}
      <Reveal className="mt-6" delay={60}>
        <ActiveSnapshotCard active={active} loading={active === null && !error} />
      </Reveal>

      <p className="mt-6 text-xs font-semibold uppercase tracking-wider text-slate-500">Bulk campaigns</p>
      <Reveal className="mt-2 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        {STEPS.map((s) => (
          <Link
            key={s.n}
            href={s.href}
            className="group flex gap-3 rounded-2xl border border-slate-200/80 bg-white p-4 shadow-card transition hover:-translate-y-0.5 hover:border-brand-300 hover:shadow-lift"
          >
            <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-sm font-bold text-white ${s.color}`}>{s.n}</span>
            <span className="min-w-0">
              <span className="flex items-center gap-1 font-semibold text-brand-900">
                {s.title}
                <span className="text-brand-400 transition group-hover:translate-x-0.5" aria-hidden="true">→</span>
              </span>
              <span className="mt-0.5 block text-sm text-slate-500">{s.text}</span>
            </span>
          </Link>
        ))}
      </Reveal>

      <p className="mt-6 text-xs font-semibold uppercase tracking-wider text-slate-500">One email at a time</p>
      <Reveal className="mt-2 grid gap-4 md:grid-cols-2">
        {ONE_OFF.map((s) => (
          <Link
            key={s.href}
            href={s.href}
            className="group rounded-2xl border border-slate-200/80 bg-white p-4 shadow-card transition hover:-translate-y-0.5 hover:border-brand-300 hover:shadow-lift"
          >
            <span className="flex items-center gap-1 font-semibold text-brand-900">
              {s.title}
              <span className="text-brand-400 transition group-hover:translate-x-0.5" aria-hidden="true">→</span>
            </span>
            <span className="mt-0.5 block text-sm text-slate-500">{s.text}</span>
          </Link>
        ))}
      </Reveal>

      {/* Secondary panels live in their own tabs so the primary view stays clean. */}
      <Reveal className="mt-8">
        <Tabs
          tabs={[
            { id: "status", label: "Lead status", badge: total || undefined },
            { id: "campaigns", label: "Recent campaigns", badge: campaigns.length || undefined },
            { id: "export", label: "Export" },
          ]}
          active={tab}
          onChange={setTab}
        />
        <div className="mt-4">
          {tab === "status" && (
            <Card title="Lead status breakdown" description="Current lead_status values in the database">
              {total === 0 ? (
                <p className="text-sm text-slate-500">No leads found yet. Use FIND BUSINESSES to start.</p>
              ) : (
                <ul className="space-y-2">
                  {Object.entries(counts)
                    .sort((a, b) => b[1] - a[1])
                    .map(([k, v]) => (
                      <li key={k} className="flex items-center gap-3">
                        <span className="w-28">
                          <Badge value={k} />
                        </span>
                        <div className="h-2 flex-1 rounded-full bg-slate-100">
                          <div className={`h-2 rounded-full ${STATUS_BAR[k] || "bg-brand-500"}`} style={{ width: `${(v / total) * 100}%` }} />
                        </div>
                        <span className="w-10 text-right text-sm tabular-nums text-slate-700">{v}</span>
                      </li>
                    ))}
                </ul>
              )}
            </Card>
          )}

          {tab === "campaigns" && (
            <Card title="Recent campaigns" actions={<Link className="text-sm font-medium text-brand-700 hover:underline" href="/history">View all</Link>}>
              {campaigns.length === 0 ? (
                <p className="text-sm text-slate-500">No campaigns yet.</p>
              ) : (
                <ul className="divide-y divide-slate-100 text-sm">
                  {campaigns.map((c) => (
                    <li key={c.campaign_id} className="flex items-center justify-between py-2">
                      <div>
                        <p className="font-medium text-slate-800">{c.name || c.campaign_id}</p>
                        <p className="text-xs text-slate-500">{formatDate(c.started_at)}</p>
                      </div>
                      <div className="flex gap-1">
                        {c.sent > 0 && <Badge value={`${c.sent} SENT`} />}
                        {c.dry_run > 0 && <Badge value={`${c.dry_run} DRY RUN`} />}
                        {c.failed > 0 && <Badge value={`FAILED ${c.failed}`} />}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          )}

          {tab === "export" && (
            <Card title="Export to Excel" description="Downloads a real .xlsx generated by the backend">
              <ExportControls />
            </Card>
          )}
        </div>
      </Reveal>
    </>
  );
}
