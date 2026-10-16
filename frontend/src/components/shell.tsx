"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { Fragment, useState } from "react";
import { useAppState } from "@/lib/app-state";
import { API_BASE_URL } from "@/lib/api";
import { CuibexMark, CuibexWordmark, TriBar } from "./brand";
import { Badge, cx, Metric, ProgressBar } from "./ui";
import type { Job } from "@/lib/types";

const NAV: { href: string; label: string; icon: string; section?: string }[] = [
  { href: "/", label: "Dashboard", icon: "▦" },
  { href: "/search", label: "Find Businesses", icon: "⌕" },
  { href: "/qualify", label: "Qualify Leads", icon: "◎" },
  { href: "/campaigns", label: "Campaigns", icon: "✉" },
  { href: "/website-outreach", label: "Website Outreach", icon: "🌐" },
  { href: "/manual-email", label: "Manual Email", icon: "✎" },
  { href: "/history", label: "Campaign History", icon: "⟲" },
  { href: "/crm", label: "CRM Overview", icon: "▤", section: "CRM Analytics" },
  { href: "/crm/campaigns", label: "Campaign Metrics", icon: "▥" },
  { href: "/crm/calendar", label: "Active & Archive", icon: "▩" },
  { href: "/crm/reports", label: "Reports", icon: "▧" },
  { href: "/settings", label: "Settings", icon: "⚙" },
];

/** Exact match for index routes, prefix match for the rest. */
function isActive(pathname: string, href: string) {
  if (href === "/" || href === "/crm") return pathname === href;
  return pathname.startsWith(href);
}

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname() || "/";
  const { config, configError, dryRun } = useAppState();
  const [open, setOpen] = useState(false);

  return (
    <div className="min-h-screen">
      {/* Mobile top bar */}
      <div className="sticky top-0 z-40 flex items-center justify-between bg-brand-950 px-4 py-3 text-white lg:hidden">
        <div className="flex items-center gap-2.5">
          <CuibexMark className="h-8 w-8" />
          <CuibexWordmark dark tagline={false} />
        </div>
        <button
          onClick={() => setOpen((v) => !v)}
          aria-label="Toggle navigation"
          aria-expanded={open}
          className="rounded-lg px-2.5 py-1.5 ring-1 ring-white/25 hover:bg-white/10"
        >
          ☰
        </button>
      </div>
      <TriBar className="rounded-none lg:hidden" />

      {open && <div className="fixed inset-0 z-20 bg-brand-950/40 lg:hidden" onClick={() => setOpen(false)} aria-hidden="true" />}

      <aside
        className={cx(
          "fixed inset-y-0 left-0 z-30 w-64 flex-col bg-gradient-to-b from-brand-950 via-brand-900 to-brand-950 text-brand-100 lg:flex",
          open ? "flex" : "hidden",
        )}
      >
        <TriBar className="rounded-none" />
        <Link href="/" className="flex items-center gap-3 px-5 pb-5 pt-6" onClick={() => setOpen(false)}>
          <CuibexMark className="h-11 w-11 shrink-0 drop-shadow" />
          <CuibexWordmark dark />
        </Link>
        <p className="px-6 pb-2 text-[10px] font-semibold uppercase tracking-[0.16em] text-brand-300/70">Lead CRM</p>
        <nav className="flex-1 space-y-0.5 overflow-y-auto px-3">
          {NAV.map((n, i) => {
            const active = isActive(pathname, n.href);
            const showSection = n.section && n.section !== NAV[i - 1]?.section;
            return (
              <Fragment key={n.href}>
                {showSection && (
                  <p className="px-3 pb-1 pt-4 text-[10px] font-semibold uppercase tracking-[0.16em] text-brand-300/70">
                    {n.section}
                  </p>
                )}
                <Link
                  href={n.href}
                  onClick={() => setOpen(false)}
                  aria-current={active ? "page" : undefined}
                  className={cx(
                    "group relative flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition",
                    active ? "bg-white/10 text-white shadow-inner" : "text-brand-200 hover:bg-white/5 hover:text-white",
                  )}
                >
                  <span
                    className={cx(
                      "absolute left-0 top-1/2 h-5 w-1 -translate-y-1/2 rounded-r-full transition",
                      active ? "bg-cube-green" : "bg-transparent group-hover:bg-white/20",
                    )}
                    aria-hidden="true"
                  />
                  <span
                    className={cx(
                      "flex h-7 w-7 items-center justify-center rounded-md text-sm transition",
                      active ? "bg-cube-green/20 text-cube-yellow" : "bg-white/5 text-brand-200 group-hover:text-white",
                    )}
                  >
                    {n.icon}
                  </span>
                  {n.label}
                </Link>
              </Fragment>
            );
          })}
        </nav>
        <div className="m-3 space-y-2 rounded-xl bg-white/5 p-4 text-xs ring-1 ring-white/10">
          <div className="flex items-center justify-between">
            <span className="text-brand-200">Mode</span>
            <span
              className={cx(
                "rounded-md px-2 py-0.5 font-semibold",
                dryRun ? "bg-cube-yellow/15 text-cube-yellow" : "bg-cube-red/20 text-[#ff9aa2]",
              )}
            >
              {dryRun ? "DRY RUN" : "LIVE SEND"}
            </span>
          </div>
          {config && (
            <>
              <Integration name="Foursquare" ok={config.configured.foursquare} />
              <Integration name="Gemini AI" ok={config.configured.gemini} />
              <Integration name="SMTP" ok={config.configured.smtp} />
            </>
          )}
          {configError && <p className="text-[#ff9aa2]">Backend offline</p>}
          <p className="truncate pt-1 text-brand-300/60" title={API_BASE_URL}>
            API: {API_BASE_URL}
          </p>
        </div>
      </aside>

      <main className="lg:pl-64">
        <div className="mx-auto max-w-[1400px] px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
          {configError && (
            <div role="alert" className="mb-6 rounded-lg border border-l-4 border-cube-red/25 border-l-cube-red bg-cube-red-light px-4 py-3 text-sm text-[#7f1d1d]">
              <p className="font-semibold">Backend unavailable</p>
              <p>{configError}</p>
            </div>
          )}
          {children}
          <footer className="mt-12 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-4 text-xs text-slate-400">
            <span>© CUIBEX · Innovation. Strategy. Precision</span>
            <span>Lead Management & Email Automation</span>
          </footer>
        </div>
      </main>
    </div>
  );
}

function Integration({ name, ok }: { name: string; ok: boolean }) {
  return (
    <div className="flex items-center justify-between">
      <span className="text-brand-200">{name}</span>
      <span className={cx("flex items-center gap-1.5", ok ? "text-[#7fd99a]" : "text-cube-yellow")}>
        <span className={cx("h-1.5 w-1.5 rounded-full", ok ? "bg-cube-green" : "bg-cube-yellow")} aria-hidden="true" />
        {ok ? "configured" : "not set"}
      </span>
    </div>
  );
}

const STAT_DEFS: { key: keyof NonNullable<ReturnType<typeof useAppState>["stats"]>; label: string; hint: string; accent: string }[] = [
  { key: "businesses_found", label: "Businesses Found", hint: "All lead rows in the database", accent: "bg-brand-600" },
  { key: "unique_businesses", label: "Unique Businesses", hint: "Distinct business names", accent: "bg-brand-400" },
  { key: "emails_found", label: "Emails Found", hint: "Leads with an email address", accent: "bg-cube-yellow" },
  { key: "verified_emails", label: "Verified Emails", hint: "Email status VALID / VERIFIED", accent: "bg-cube-yellow" },
  { key: "quality_leads", label: "Quality Leads", hint: "Lead status QUALIFIED", accent: "bg-cube-green" },
  { key: "ready_to_send", label: "Ready To Send", hint: "Passes all sending rules", accent: "bg-cube-green" },
  { key: "emails_sent", label: "Emails Sent", hint: "email_sent = 1", accent: "bg-cube-red" },
];

export function StatsRow() {
  const { stats, statsError } = useAppState();
  return (
    <div>
      {statsError && (
        <div role="alert" className="mb-3 rounded-lg border border-l-4 border-cube-red/25 border-l-cube-red bg-cube-red-light px-4 py-2 text-sm text-[#7f1d1d]">
          Could not load statistics: {statsError}
        </div>
      )}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 xl:grid-cols-7" data-testid="stats">
        {STAT_DEFS.map((s) => (
          <Metric key={s.key} label={s.label} value={stats ? stats[s.key] : "–"} hint={s.hint} accentColor={s.accent} />
        ))}
      </div>
    </div>
  );
}

export function JobPanel({ job, error, title }: { job: Job | null; error?: string | null; title: string }) {
  const [showLog, setShowLog] = useState(false);
  if (!job && !error) return null;
  const running = job && (job.status === "running" || job.status === "queued");
  return (
    <div className="rounded-2xl border border-slate-200/80 bg-white p-4 shadow-card" data-testid="job-panel">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <p className="text-sm font-semibold text-brand-900">{title}</p>
          {job && <Badge value={job.status} />}
        </div>
        {job && job.logs.length > 0 && (
          <button className="text-xs font-medium text-brand-700 hover:underline" onClick={() => setShowLog((v) => !v)}>
            {showLog ? "Hide" : "Show"} log ({job.logs.length})
          </button>
        )}
      </div>
      {running && (
        <div className="space-y-1">
          <ProgressBar current={job!.progress.current} total={job!.progress.total} />
          <p className="text-xs text-slate-500">
            {job!.progress.total > 0 && `${job!.progress.current}/${job!.progress.total} · `}
            {job!.progress.message || "Working…"}
          </p>
        </div>
      )}
      {job?.status === "failed" && <p className="text-sm text-rose-700">{job.error}</p>}
      {error && <p className="text-sm text-rose-700">{error}</p>}
      {showLog && job && (
        <pre className="mt-3 max-h-72 overflow-auto rounded-lg bg-brand-950 p-3 text-xs leading-relaxed text-brand-100">
          {job.logs.map((l) => `[${l.t.slice(11, 19)}] ${l.msg}`).join("\n")}
        </pre>
      )}
    </div>
  );
}
