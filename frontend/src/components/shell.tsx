
"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { Fragment, useEffect, useRef, useState } from "react";
import { useAppState } from "@/lib/app-state";
import { API_BASE_URL, api } from "@/lib/api";
import { OnexaLogo, TriBar } from "./brand";
import { Badge, cx, Metric, Modal, ProgressBar } from "./ui";
import { AnimatedNumber } from "./motion";
import type { CampaignQueueItem, Job } from "@/lib/types";
import { useAuth } from "./auth-provider";
import { NotificationBell, NotificationsProvider, displayName } from "./notifications";
import { applyLayout, DEFAULT_LAYOUT, LAYOUT_KEY } from "@/lib/layout";

const NAV: { href: string; label: string; icon: string; section?: string }[] = [
  { href: "/", label: "Dashboard", icon: "▦" },
  { href: "/discovery", label: "Business Discovery", icon: "?" },
  { href: "/leads", label: "Google leads", icon: "?" },
  { href: "/business-website-extractor", label: "Directory leads", icon: "↗" },
  { href: "/website-outreach", label: "Website Outreach", icon: "🌐" },
  { href: "/manual-email", label: "Manual Email", icon: "✎" },
  { href: "/history", label: "Campaign History", icon: "⟲" },
  { href: "/campaign-queue", label: "Campaign Queue", icon: "✉" },
  { href: "/crm", label: "Business Overview", icon: "▤", section: "Business Analytics" },
  { href: "/crm/campaigns", label: "Campaign Metrics", icon: "▥", section: "Business Analytics" },
  { href: "/crm/calendar", label: "Active & Archive", icon: "▩", section: "Business Analytics" },
  { href: "/crm/reports", label: "Reports", icon: "▧", section: "Business Analytics" },
  { href: "/settings", label: "Settings", icon: "⚙" },
];

const COLLAPSE_KEY = "onexa.sidebar.collapsed";

/** Exact match for index routes, prefix match for the rest. */
function isActive(pathname: string, href: string) {
  if (href === "/" || href === "/crm") return pathname === href;
  return pathname.startsWith(href);
}

/** The most specific nav entry for the current path, used by the breadcrumb. */
function currentNav(pathname: string) {
  let best: (typeof NAV)[number] | null = null;

  for (const n of NAV) {
    if (isActive(pathname, n.href) && (!best || n.href.length > best.href.length)) {
      best = n;
    }
  }

  return best;
}

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname() || "/";
  const { config, configError, dryRun } = useAppState();
  const { user, signOut } = useAuth();
  const [open, setOpen] = useState(false);
  const [layoutPosition, setLayoutPosition] = useState<"left" | "right" | "top" | "bottom">("left");
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [activeCampaigns, setActiveCampaigns] = useState<number | null>(null);
  const [runningCampaigns, setRunningCampaigns] = useState<CampaignQueueItem[]>([]);
  const [campaignPopupOpen, setCampaignPopupOpen] = useState(false);
  const [campaignBadgePos, setCampaignBadgePos] = useState<{ x: number; y: number } | null>(null);
  const [layoutReady, setLayoutReady] = useState(false);
  const dragOffset = useRef<{ x: number; y: number } | null>(null);
  const dragOrigin = useRef<{ x: number; y: number } | null>(null);
  const didDrag = useRef(false);

  // Restore the desktop collapse preference after mount so the server and the
  // first client render agree (no hydration mismatch).
  useEffect(() => {
    try {
      const raw = localStorage.getItem(`${LAYOUT_KEY}.${user?.id ?? "local"}`);
      const next = raw ? { ...DEFAULT_LAYOUT, ...JSON.parse(raw) } : DEFAULT_LAYOUT;
      const savedCollapse = localStorage.getItem(COLLAPSE_KEY) || localStorage.getItem(["cubix", "sidebar", "collapsed"].join("."));
      const legacyCollapsed = savedCollapse === "1";
      const position = ["left", "right", "top", "bottom"].includes(next.position) ? next.position : "left";
      setLayoutPosition(position);
      setSidebarCollapsed(legacyCollapsed);
      applyLayout({ position });
      setLayoutReady(true);
    } catch {
      /* storage unavailable — keep the default */
      setLayoutReady(true);
    }
  }, [user?.id]);

  useEffect(() => {
    const key = `${LAYOUT_KEY}.${user?.id ?? "local"}`;
    const refreshPosition = () => {
      try {
        const raw = localStorage.getItem(key);
        const saved = raw ? JSON.parse(raw) : DEFAULT_LAYOUT;
        const position = ["left", "right", "top", "bottom"].includes(saved.position) ? saved.position : "left";
        setLayoutPosition(position);
        applyLayout({ position });
      } catch { /* keep the current position */ }
    };
    window.addEventListener("onexa-layout-change", refreshPosition);
    window.addEventListener("storage", refreshPosition);
    return () => { window.removeEventListener("onexa-layout-change", refreshPosition); window.removeEventListener("storage", refreshPosition); };
  }, [user?.id]);

  // Always close the mobile drawer when the route changes.
  useEffect(() => {
    setOpen(false);
  }, [pathname]);

  useEffect(() => {
    if (!user) return;
    let alive = true;
    const refresh = () => api.campaignQueue("all").then(({ campaigns }) => {
      if (alive) {
        const running = campaigns.filter((c) => c.status === "RUNNING" || c.jobs_processing > 0 || c.execution_status === "PROCESSING");
        setRunningCampaigns(running);
        setActiveCampaigns(running.length);
      }
    }).catch(() => { if (alive) { setActiveCampaigns(null); setRunningCampaigns([]); } });
    try {
      const saved = localStorage.getItem("onexa.activeCampaignBadge");
      if (saved) setCampaignBadgePos(JSON.parse(saved));
    } catch { /* use the default position */ }
    void refresh();
    const timer = window.setInterval(refresh, 15000);
    return () => { alive = false; window.clearInterval(timer); };
  }, [user]);

  const toggleCollapsed = () => {
    setSidebarCollapsed((v) => {
      const next = !v;

      try {
        localStorage.setItem(COLLAPSE_KEY, next ? "1" : "0");
      } catch {
        /* ignore */
      }

      return next;
    });
  };
  const position = layoutPosition;
  const collapsed = sidebarCollapsed;

  const crumb = currentNav(pathname);
  const crumbLabel = crumb?.label ?? "Dashboard";

  return (
    <NotificationsProvider>
      <div className="min-h-screen app-workspace" data-nav-position={layoutReady ? position : "left"}>
      <aside
        data-open={open ? "true" : "false"}
        className={cx(
          "app-sidebar fixed inset-y-0 z-30 flex w-64 flex-col bg-gradient-to-b from-brand-950 via-brand-900 to-brand-950 text-brand-100",
          position === "right" ? "right-0" : "left-0",
          layoutReady && (position === "top" || position === "bottom") && "layout-horizontal-position",
          collapsed ? "lg:w-[4.75rem]" : "lg:w-64"
        )}
      >
        <TriBar className="rounded-none" />

        <div
          className={cx(
            "flex items-center gap-3 px-5 pb-5 pt-6",
            collapsed && "lg:justify-center lg:px-0"
          )}
        >
          <Link
            href="/"
            className="flex min-w-0 items-center gap-3"
            onClick={() => setOpen(false)}
          >
            <OnexaLogo className={cx("h-12 w-44 shrink-0", collapsed && "lg:w-11")} priority />
          </Link>
        </div>

        <p
          className={cx(
            "px-6 pb-2 text-[10px] font-semibold uppercase tracking-[0.16em] text-brand-300/70",
            collapsed && "lg:hidden"
          )}
        >
          ONEXA Insight
        </p>

        <nav className="flex-1 space-y-0.5 overflow-y-auto px-3">
          {NAV.map((n, i) => {
            const active = isActive(pathname, n.href);
            const showSection = n.section && n.section !== NAV[i - 1]?.section;

            return (
              <Fragment key={n.href}>
                {showSection && (
                  <p
                    className={cx(
                      "px-3 pb-1 pt-4 text-[10px] font-semibold uppercase tracking-[0.16em] text-brand-300/70",
                      collapsed && "lg:hidden"
                    )}
                  >
                    {n.section}
                  </p>
                )}

                <Link
                  href={n.href}
                  onClick={() => setOpen(false)}
                  aria-current={active ? "page" : undefined}
                  title={collapsed ? n.label : undefined}
                  className={cx(
                    "group relative flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition duration-fast ease-standard",
                    collapsed && "lg:justify-center lg:px-0",
                    active
                      ? "bg-white/10 text-white shadow-inner"
                      : "text-brand-200 hover:bg-white/5 hover:text-white"
                  )}
                >
                  <span
                    className={cx(
                      "absolute left-0 top-1/2 h-5 w-1 -translate-y-1/2 rounded-r-full transition duration-base ease-standard",
                      active ? "bg-brand-600" : "bg-transparent group-hover:bg-white/20"
                    )}
                    aria-hidden="true"
                  />

                  <span
                    className={cx(
                      "flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-sm transition duration-fast ease-standard",
                      active
                        ? "bg-brand-700/20 text-brand-200"
                        : "bg-white/5 text-brand-200 group-hover:text-white"
                    )}
                  >
                    {n.icon}
                  </span>

                  <span className={cx("truncate", collapsed && "lg:hidden")}>
                    {n.label}
                  </span>
                </Link>
              </Fragment>
            );
          })}
        </nav>

        <button
          type="button"
          onClick={toggleCollapsed}
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          aria-pressed={collapsed}
          title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          className={cx(
            "mx-3 mb-2 hidden items-center gap-2 rounded-lg px-3 py-2 text-xs font-medium text-brand-200 ring-1 ring-white/10 transition duration-fast ease-standard hover:bg-white/5 hover:text-white lg:flex",
            collapsed && "justify-center"
          )}
        >
          <span
            className={cx(
              "text-base leading-none transition-transform duration-slow ease-standard",
              collapsed && "rotate-180"
            )}
            aria-hidden="true"
          >
            «
          </span>
          {!collapsed && <span>Collapse</span>}
        </button>

        <div
          className={cx(
            "m-3 space-y-2 rounded-xl bg-white/5 p-4 text-xs ring-1 ring-white/10",
            collapsed && "lg:hidden"
          )}
        >
          <div className="flex items-center justify-between">
            <span className="text-brand-200">Mode</span>
            <span
              className={cx(
                "rounded-md px-2 py-0.5 font-semibold",
                dryRun
                  ? "bg-brand-700/20 text-brand-200"
                  : "bg-red-100 text-red-700"
              )}
            >
              {dryRun ? "DRY RUN" : "LIVE SEND"}
            </span>
          </div>

          {config && (
            <>
              {config.integrations && config.integrations.length ? (
                // Ordered by the backend: ONEXA Personalized Intelligence,
                // Foursquare, SMTP, OpenStreetMap, Overture Maps, then any others.
                config.integrations.map((item) => (
                  <Integration
                    key={item.key}
                    name={item.name}
                    ok={item.ok}
                    label={item.label}
                    detail={item.detail}
                    checkKey={item.key === "osm" || item.key === "overture" ? item.key : undefined}
                  />
                ))
              ) : (
                <>
                  <Integration name="ONEXA Personalized Intelligence" ok={config.configured.gemini} />
                  <Integration name="Foursquare" ok={config.configured.foursquare} />
                  <Integration name="SMTP" ok={config.configured.smtp} />
                </>
              )}
            </>
          )}

          {configError && <p className="text-[#ff9aa2]">Backend offline</p>}

          <p className="truncate pt-1 text-brand-300/60" title={API_BASE_URL}>
            API: {API_BASE_URL}
          </p>
        </div>
      </aside>

      <main
        className={cx(
          "min-w-0 transition-[padding] duration-slow ease-standard",
          !layoutReady || position === "left" ? (collapsed ? "lg:pl-[4.75rem]" : "lg:pl-64") : "",
          layoutReady && position === "right" ? (collapsed ? "lg:pr-[4.75rem]" : "lg:pr-64") : "",
          layoutReady && position === "top" ? "layout-content-top" : "",
          layoutReady && position === "bottom" ? "layout-content-bottom" : ""
        )}
      >
          <div className="mx-auto w-full max-w-[1600px] min-w-0 px-3 py-4 sm:px-6 sm:py-6 lg:px-8 lg:py-8">
          <nav
            aria-label="Breadcrumb"
            className="mb-4 flex flex-wrap items-center gap-1.5 text-xs text-slate-500"
          >
            {crumbLabel === "Dashboard" ? (
              <span className="font-medium text-brand-800" aria-current="page">
                Dashboard
              </span>
            ) : (
              <>
                <Link
                  href="/"
                  className="rounded px-1 py-0.5 transition duration-fast ease-standard hover:bg-slate-100 hover:text-brand-700"
                >
                  Home
                </Link>

                {crumb?.section && (
                  <>
                    <span aria-hidden="true" className="text-slate-300">
                      /
                    </span>
                    <span className="px-1 py-0.5">{crumb.section}</span>
                  </>
                )}

                <span aria-hidden="true" className="text-slate-300">
                  /
                </span>

                <span
                  className="px-1 py-0.5 font-medium text-brand-800"
                  aria-current="page"
                >
                  {crumbLabel}
                </span>
              </>
            )}
          </nav>

          <div className="mb-5 flex min-w-0 flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-2.5 shadow-sm">
            <p className="min-w-0 text-sm font-medium text-brand-900">
              Signed in as{" "}
              <span className="font-semibold" data-testid="signed-in-name">
                {user ? displayName(user) : ""}
              </span>
              {user?.username && (
                <span
                  className="ml-2 text-xs font-normal text-slate-500"
                  data-testid="signed-in-username"
                >
                  @{user.username}
                </span>
              )}
              <span className="ml-2 rounded-full bg-brand-50 px-2 py-0.5 text-xs capitalize text-brand-700">
                {user?.role}
              </span>
            </p>

            <div className="ml-auto flex shrink-0 items-center gap-3">
              <NotificationBell />
              <button
                type="button"
                onClick={signOut}
                className="text-sm font-medium text-brand-700 hover:underline"
              >
                Sign out
              </button>
            </div>
          </div>

          {configError && (
            <div
              role="alert"
              className="mb-6 rounded-lg border border-l-4 border-red-200 border-l-red-500 bg-red-50 px-4 py-3 text-sm text-[#7f1d1d]"
            >
              <p className="font-semibold">Backend unavailable</p>
              <p>{configError}</p>
            </div>
          )}

          {/* Keyed by route so each page fades in as it mounts. */}
          <div key={pathname} className="animate-page-in">
            {children}
          </div>

          <footer className="mt-12 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-4 text-xs text-slate-400">
            <span>ONEXA Insight</span>
            <span>AI-Powered Business Automation Intelligence</span>
          </footer>
        </div>
      </main>
      {user && <button
        type="button"
        aria-label={`Active campaigns: ${activeCampaigns ?? "unavailable"}${activeCampaigns === 1 ? " running" : activeCampaigns && activeCampaigns > 1 ? " running" : ""}`}
        onClick={() => { if (didDrag.current) { didDrag.current = false; return; } setCampaignPopupOpen(true); }}
        onPointerDown={(event) => {
          const rect = event.currentTarget.getBoundingClientRect();
          dragOrigin.current = { x: event.clientX, y: event.clientY };
          didDrag.current = false;
          dragOffset.current = { x: event.clientX - rect.left, y: event.clientY - rect.top };
          event.currentTarget.setPointerCapture(event.pointerId);
        }}
        onPointerMove={(event) => {
          if (!dragOffset.current) return;
          if (dragOrigin.current && (Math.abs(event.clientX - dragOrigin.current.x) > 4 || Math.abs(event.clientY - dragOrigin.current.y) > 4)) didDrag.current = true;
          const x = Math.max(8, Math.min(window.innerWidth - event.currentTarget.offsetWidth - 8, event.clientX - dragOffset.current.x));
          const y = Math.max(8, Math.min(window.innerHeight - event.currentTarget.offsetHeight - 8, event.clientY - dragOffset.current.y));
          setCampaignBadgePos({ x, y });
        }}
        onPointerUp={() => {
          dragOffset.current = null;
          dragOrigin.current = null;
          if (campaignBadgePos) try { localStorage.setItem("onexa.activeCampaignBadge", JSON.stringify(campaignBadgePos)); } catch { /* ignore */ }
        }}
        className="fixed z-40 flex touch-none cursor-grab items-center gap-2 rounded-full border border-brand-200 bg-white px-3 py-2 text-xs font-semibold text-brand-900 shadow-lg active:cursor-grabbing sm:text-sm"
        style={campaignBadgePos ? { left: campaignBadgePos.x, top: campaignBadgePos.y } : { right: 20, bottom: 84 }}
      >
        <span className={`h-2 w-2 rounded-full ${activeCampaigns ? "animate-pulse bg-brand-400 motion-reduce:animate-none" : "bg-slate-400"}`} />
        Active Campaigns: {activeCampaigns === null ? "—" : activeCampaigns}{activeCampaigns ? " Running" : ""}
      </button>}
      <Modal open={campaignPopupOpen} title={`Running campaigns (${activeCampaigns ?? "—"})`} onClose={() => setCampaignPopupOpen(false)}>
        {activeCampaigns === null ? <p role="status">Campaign status is currently unavailable.</p> : runningCampaigns.length ? <div className="space-y-2">
          {runningCampaigns.map((campaign) => <div key={campaign.id} className="rounded-lg border border-slate-200 px-3 py-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2"><p className="font-semibold text-brand-900">{campaign.name || campaign.id}</p><Badge value={campaign.status || "RUNNING"} /></div>
            <p className="mt-1 text-xs text-slate-600">{campaign.jobs_processing} processing · {campaign.jobs_pending} queued · {campaign.accepted} accepted</p>
          </div>)}
        </div> : <p>No campaigns are running right now.</p>}
      </Modal>
      </div>
    </NotificationsProvider>
  );
}

function Integration({
  name,
  ok,
  label,
  detail,
  checkKey,
}: {
  name: string;
  ok: boolean;
  label?: string;
  detail?: string;
  checkKey?: "osm" | "overture";
}) {
  const [checked, setChecked] = useState<{ ok: boolean; text: string } | null>(null);
  const [checking, setChecking] = useState(false);
  const runCheck = async () => {
    if (!checkKey) return;
    setChecking(true);
    try {
      const r = await api.checkIntegration(checkKey);
      setChecked({ ok: Boolean(r.live), text: r.check_detail || r.detail });
    } catch (e) {
      setChecked({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setChecking(false);
    }
  };
  const shownOk = checked ? checked.ok : ok;
  const shownLabel = checked ? (checked.ok ? "reachable" : "connection error") : label || (ok ? "configured" : "not set");
  return (
    <div className="space-y-0.5">
      <div className="flex items-center justify-between gap-2" title={checked?.text || detail}>
        <span className="text-brand-200">{name}</span>
        <span className={cx("flex items-center gap-1.5 whitespace-nowrap", shownOk ? "text-[#7fd99a]" : "text-brand-400")}>
          <span
            className={cx("h-1.5 w-1.5 rounded-full", shownOk ? "bg-brand-600" : "bg-brand-400")}
            aria-hidden="true"
          />
          {shownLabel}
        </span>
      </div>
      {checkKey && (
        <button
          type="button"
          onClick={runCheck}
          disabled={checking}
          className="text-[10px] text-brand-300/70 underline-offset-2 hover:underline disabled:opacity-60"
        >
          {checking ? "checking…" : "test connection"}
        </button>
      )}
    </div>
  );
}

const STAT_DEFS: {
  key: keyof NonNullable<ReturnType<typeof useAppState>["stats"]>;
  label: string;
  hint: string;
  accent: string;
}[] = [
  {
    key: "businesses_found",
    label: "Businesses Found",
    hint: "All lead rows in the database",
    accent: "bg-brand-600",
  },
  {
    key: "unique_businesses",
    label: "Unique Businesses",
    hint: "Distinct business names",
    accent: "bg-brand-400",
  },
  {
    key: "emails_found",
    label: "Emails Found",
    hint: "Leads with an email address",
    accent: "bg-brand-400",
  },
  {
    key: "verified_emails",
    label: "Verified Emails",
    hint: "Email status VALID / VERIFIED",
    accent: "bg-brand-400",
  },
  {
    key: "quality_leads",
    label: "Quality Leads",
    hint: "Lead status QUALIFIED",
    accent: "bg-brand-600",
  },
  {
    key: "ready_to_send",
    label: "Ready To Send",
    hint: "Passes all sending rules",
    accent: "bg-brand-600",
  },
  {
    key: "emails_sent",
    label: "Emails Sent",
    hint: "email_sent = 1",
    accent: "bg-brand-700",
  },
];

export function StatsRow() {
  const { stats, statsError } = useAppState();

  return (
    <div>
      {statsError && (
        <div
          role="alert"
          className="mb-3 rounded-lg border border-l-4 border-red-200 border-l-red-500 bg-red-50 px-4 py-2 text-sm text-[#7f1d1d]"
        >
          Could not load statistics: {statsError}
        </div>
      )}

      <div
        className="grid grid-cols-1 min-[360px]:grid-cols-2 gap-3 sm:grid-cols-4 xl:grid-cols-7"
        data-testid="stats"
      >
        {STAT_DEFS.map((s, i) => (
          <div
            key={s.key}
            className="flex min-w-0 line-clamp-2 animate-fade-up"
            style={{ animationDelay: `${i * 45}ms` }}
          >
            <div className="h-full w-full [&>*]:h-full">
              <Metric
                label={s.label}
                value={stats ? <AnimatedNumber value={stats[s.key]} /> : "–"}
                hint={s.hint}
                accentColor={s.accent}
                
              />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function JobPanel({
  job,
  error,
  title,
}: {
  job: Job | null;
  error?: string | null;
  title: string;
}) {
  const [showLog, setShowLog] = useState(false);

  if (!job && !error) return null;

  const running = job && (job.status === "running" || job.status === "queued");
  const granular = job?.type === "qualify" && job.progress.total <= 12;
  const count = Math.max(0, job?.progress.total || 0);
  const current = Math.max(0, Math.min(job?.progress.current || 0, count));
  const itemLabel = job?.progress.message.match(/^Processing\s+(.*)$/i)?.[1]?.trim();

  const statusSteps = [
    "Checking the business website",
    "Matching relevant services",
    "Scoring the lead",
    "Running AI qualification",
  ];

  const stepIndex = (current + 1) % statusSteps.length;

  return (
    <div
      className="rounded-2xl border border-slate-200/80 bg-white p-4 shadow-card"
      data-testid="job-panel"
    >
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <p className="text-sm font-semibold text-brand-900">{title}</p>
          {job && <Badge value={job.status} />}
        </div>

        {job && job.logs.length > 0 && (
          <button
            className="text-xs font-medium text-brand-700 hover:underline"
            onClick={() => setShowLog((v) => !v)}
          >
            {showLog ? "Hide" : "Show"} log ({job.logs.length})
          </button>
        )}
      </div>

      {running &&
        (job!.type === "qualify" ? (
          <div className="space-y-3" aria-live="polite" aria-atomic="true">
            <div className="flex items-center gap-3 rounded-xl bg-brand-50 px-3 py-3 ring-1 ring-inset ring-brand-100">
              <span className="relative flex h-3 w-3 shrink-0" aria-hidden="true">
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-brand-600 opacity-60 motion-reduce:animate-none" />
                <span className="relative inline-flex h-3 w-3 rounded-full bg-brand-600" />
              </span>

              <div className="min-w-0 flex-1">
                <p className="text-sm font-semibold text-brand-900">
                  {granular && itemLabel
                    ? `Evaluating ${itemLabel}`
                    : "AI is evaluating your leads"}
                </p>
                <p className="mt-0.5 text-xs text-brand-700">
                  {granular
                    ? statusSteps[stepIndex]
                    : `Processing batch · ${current} of ${count} leads complete`}
                </p>
              </div>

              {count > 0 && (
                <span className="shrink-0 text-xs font-semibold tabular-nums text-brand-800">
                  {current}/{count}
                </span>
              )}
            </div>

            <ProgressBar current={current} total={count} />

            {granular && count > 0 && (
              <ol
                className="grid gap-1 sm:grid-cols-2"
                aria-label="Lead qualification progress"
              >
                {Array.from({ length: count }, (_, i) => {
                  const done = i < current;
                  const active = i === current && current < count;
                  const name = active && itemLabel ? itemLabel : `Lead ${i + 1}`;

                  return (
                    <li
                      key={i}
                      className={`flex min-w-0 items-center gap-2 rounded-md px-2 py-1.5 text-xs ${
                        active
                          ? "bg-brand-50 text-brand-900"
                          : done
                            ? "text-emerald-700"
                            : "text-slate-400"
                      }`}
                    >
                      <span
                        className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                          active
                            ? "animate-pulse bg-brand-400 motion-reduce:animate-none"
                            : done
                              ? "bg-emerald-500"
                              : "bg-slate-300"
                        }`}
                        aria-hidden="true"
                      />
                      <span className="truncate">{name}</span>
                      <span className="ml-auto shrink-0">
                        {done ? "Done" : active ? "Working" : "Queued"}
                      </span>
                    </li>
                  );
                })}
              </ol>
            )}

            {!granular && (
              <p className="text-xs text-slate-500">
                Batch progress updates are summarized to keep large runs responsive.
              </p>
            )}
          </div>
        ) : (
          <div className="space-y-1">
            <ProgressBar
              current={job!.progress.current}
              total={job!.progress.total}
            />
            <p className="text-xs text-slate-500">
              {job!.progress.total > 0 &&
                `${job!.progress.current}/${job!.progress.total} · `}
              {job!.progress.message || "Working…"}
            </p>
          </div>
        ))}

      {job?.status === "failed" && (
        <p className="text-sm text-rose-700">{job.error}</p>
      )}

      {error && <p className="text-sm text-rose-700">{error}</p>}

      {showLog && job && (
        <pre className="mt-3 max-h-72 overflow-auto rounded-lg bg-brand-950 p-3 text-xs leading-relaxed text-brand-100">
          {job.logs.map((l) => `[${l.t.slice(11, 19)}] ${l.msg}`).join("\n")}
        </pre>
      )}
    </div>
  );
}
