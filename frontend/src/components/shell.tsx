"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import type { ComponentType, ReactNode } from "react";
import { useEffect, useMemo, useState } from "react";
import {
  LuBuilding2, LuCalendar, LuChartColumn, LuChevronDown, LuClipboardCheck, LuFileInput, LuFileText, LuGlobe,
  LuHistory, LuInbox, LuLayoutDashboard, LuListChecks, LuLogOut, LuMail, LuMenu, LuMoon, LuSearch, LuSend,
  LuSettings, LuSun, LuX,
} from "react-icons/lu";
import { useAppState } from "@/lib/app-state";
import { api } from "@/lib/api";
import { THEME_EVENT, setTheme, storedTheme, type ThemeId } from "@/lib/theme";
import { Badge, cx, Modal, ProgressBar, Metric } from "./ui";
import { AnimatedNumber } from "./motion";
import type { CampaignQueueItem, Job as JobType } from "@/lib/types";
import { useAuth } from "./auth-provider";
import { NotificationBell, NotificationsProvider, displayName } from "./notifications";

type Icon = ComponentType<{ className?: string; "aria-hidden"?: boolean }>;
type NavItem = { href: string; label: string; icon: Icon };
type NavGroup = { label: string; items: NavItem[] };

const NAV_GROUPS: NavGroup[] = [
  { label: "", items: [{ href: "/", label: "Overview", icon: LuLayoutDashboard }] },
  { label: "Prospecting", items: [
    { href: "/leads", label: "Find businesses", icon: LuSearch },
    { href: "/discovery", label: "Prospects", icon: LuBuilding2 },
    { href: "/qualify", label: "Qualification", icon: LuListChecks },
    { href: "/business-website-extractor", label: "Directory import", icon: LuFileInput },
  ] },
  { label: "Outreach", items: [
    { href: "/drafts", label: "Email drafts", icon: LuInbox },
    { href: "/website-outreach", label: "Website outreach", icon: LuGlobe },
    { href: "/manual-email", label: "Compose email", icon: LuMail },
  ] },
  { label: "Campaigns", items: [
    { href: "/campaign-queue", label: "Campaign queue", icon: LuSend },
    { href: "/history", label: "History", icon: LuHistory },
  ] },
  { label: "Insights", items: [
    { href: "/crm", label: "Performance", icon: LuChartColumn },
    { href: "/crm/campaigns", label: "By campaign", icon: LuClipboardCheck },
    { href: "/crm/calendar", label: "Calendar", icon: LuCalendar },
    { href: "/crm/reports", label: "Reports", icon: LuFileText },
  ] },
  { label: "", items: [{ href: "/settings", label: "Settings", icon: LuSettings }] },
];

const ROUTES = NAV_GROUPS.flatMap((group) => group.items.map((item) => ({ ...item, group: group.label || item.label })));

function isCurrent(pathname: string, href: string) {
  if (href === "/") return pathname === "/";
  return pathname === href || pathname.startsWith(`${href}/`);
}

function routeFor(pathname: string) {
  if (pathname.startsWith("/drafts/")) return { label: "Email review", group: "Outreach" };
  if (pathname.startsWith("/discovery/review/")) return { label: "Email review", group: "Outreach" };
  const match = [...ROUTES].sort((a, b) => b.href.length - a.href.length).find((item) => isCurrent(pathname, item.href));
  return match ? { label: match.label, group: match.group } : { label: "ONEXA", group: "" };
}

export function useTheme(): [ThemeId, (theme: ThemeId) => void] {
  const [theme, setLocal] = useState<ThemeId>("navy");
  useEffect(() => {
    setLocal(storedTheme());
    const sync = () => setLocal(storedTheme());
    window.addEventListener(THEME_EVENT, sync);
    window.addEventListener("storage", sync);
    return () => { window.removeEventListener(THEME_EVENT, sync); window.removeEventListener("storage", sync); };
  }, []);
  return [theme, (next) => { setTheme(next); setLocal(next); }];
}

export function ThemeSwitch({ className }: { className?: string }) {
  const [theme, change] = useTheme();
  return (
    <div className={cx("theme-switch", className)} role="radiogroup" aria-label="Theme">
      <button type="button" role="radio" aria-checked={theme === "navy"} onClick={() => change("navy")} className={cx(theme === "navy" && "is-active")}>
        <LuSun aria-hidden className="h-3.5 w-3.5" />Navy
      </button>
      <button type="button" role="radio" aria-checked={theme === "graphite"} onClick={() => change("graphite")} className={cx(theme === "graphite" && "is-active")}>
        <LuMoon aria-hidden className="h-3.5 w-3.5" />Graphite
      </button>
    </div>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname() || "/";
  const router = useRouter();
  const { config, configError, dryRun } = useAppState();
  const { user, signOut } = useAuth();
  const [navOpen, setNavOpen] = useState(false);
  const [commandOpen, setCommandOpen] = useState(false);
  const [commandQuery, setCommandQuery] = useState("");
  const [runningCampaigns, setRunningCampaigns] = useState<CampaignQueueItem[] | null>(null);
  const [campaignPopupOpen, setCampaignPopupOpen] = useState(false);
  const current = useMemo(() => routeFor(pathname), [pathname]);
  const accountName = user ? displayName(user) : "Workspace";

  useEffect(() => { setNavOpen(false); }, [pathname]);

  useEffect(() => {
    const shortcut = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setCommandOpen(true);
      }
    };
    document.addEventListener("keydown", shortcut);
    return () => document.removeEventListener("keydown", shortcut);
  }, []);

  // Remember the scroll position per route so returning to a long table keeps the place.
  useEffect(() => {
    const key = `onexa.scroll.${user?.id ?? "local"}.${pathname}`;
    let saveTimer: number | undefined;
    const save = () => {
      if (saveTimer) window.clearTimeout(saveTimer);
      saveTimer = window.setTimeout(() => {
        try { sessionStorage.setItem(key, String(window.scrollY)); } catch { /* optional */ }
      }, 120);
    };
    const restore = window.requestAnimationFrame(() => {
      try {
        const y = Number(sessionStorage.getItem(key));
        if (Number.isFinite(y) && y > 0) window.scrollTo({ top: y, behavior: "auto" });
      } catch { /* optional */ }
    });
    window.addEventListener("scroll", save, { passive: true });
    return () => {
      window.cancelAnimationFrame(restore);
      window.removeEventListener("scroll", save);
      if (saveTimer) window.clearTimeout(saveTimer);
    };
  }, [pathname, user?.id]);

  useEffect(() => {
    if (!user) return;
    let alive = true;
    const refresh = () => api.campaignQueue("all").then(({ campaigns }) => {
      if (!alive) return;
      setRunningCampaigns(campaigns.filter((campaign) => campaign.status === "RUNNING" || campaign.jobs_processing > 0 || campaign.execution_status === "PROCESSING"));
    }).catch(() => { if (alive) setRunningCampaigns(null); });
    void refresh();
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") void refresh(); }, 30000);
    return () => { alive = false; window.clearInterval(timer); };
  }, [user]);

  const activeCount = runningCampaigns?.length ?? null;
  const matches = ROUTES.filter((item) => `${item.group} ${item.label}`.toLowerCase().includes(commandQuery.trim().toLowerCase()));

  return (
    <NotificationsProvider>
      <div className="app-root">
        <aside className={cx("app-nav", navOpen && "is-open")} aria-label="Main navigation">
          <div className="app-nav-brand">
            <Link href="/" className="app-brand" aria-label="ONEXA overview">
              <span className="app-brand-mark" aria-hidden="true">O</span>
              <span>ONEXA</span>
            </Link>
            <button type="button" className="app-nav-close" onClick={() => setNavOpen(false)} aria-label="Close navigation"><LuX aria-hidden className="h-5 w-5" /></button>
          </div>
          <nav className="app-nav-scroll">
            {NAV_GROUPS.map((group, index) => (
              <div className="app-nav-group" key={group.label || `group-${index}`}>
                {group.label && <p className="app-nav-label">{group.label}</p>}
                {group.items.map((item) => {
                  const active = isCurrent(pathname, item.href) && !(item.href === "/crm" && pathname !== "/crm");
                  const ItemIcon = item.icon;
                  return (
                    <Link key={item.href} href={item.href} aria-current={active ? "page" : undefined} className={cx("app-nav-link", active && "is-active")} onMouseEnter={() => router.prefetch(item.href)}>
                      <ItemIcon aria-hidden className="h-4 w-4 shrink-0" />
                      <span>{item.label}</span>
                    </Link>
                  );
                })}
              </div>
            ))}
          </nav>
          <div className="app-nav-footer">
            <ThemeSwitch />
            <details className="app-account">
              <summary aria-label="Account menu">
                <span className="app-avatar" aria-hidden="true">{(accountName.trim()[0] || "U").toUpperCase()}</span>
                <span className="app-account-name">{accountName}<small>{user?.role === "admin" ? "Administrator" : "Member"}</small></span>
                <LuChevronDown aria-hidden className="h-4 w-4" />
              </summary>
              <div className="app-account-menu">
                <Link href="/settings">Settings</Link>
                <button type="button" onClick={signOut}><LuLogOut aria-hidden className="h-4 w-4" />Sign out</button>
              </div>
            </details>
          </div>
        </aside>
        {navOpen && <button type="button" className="app-nav-backdrop" aria-label="Close navigation" onClick={() => setNavOpen(false)} />}

        <div className="app-main">
          <header className="app-topbar">
            <button type="button" className="app-menu-button" onClick={() => setNavOpen(true)} aria-label="Open navigation"><LuMenu aria-hidden className="h-5 w-5" /></button>
            <p className="app-location">{current.group && current.group !== current.label && <><span>{current.group}</span><span aria-hidden="true">/</span></>}<strong>{current.label}</strong></p>
            <div className="app-topbar-actions">
              <button type="button" className="app-command-trigger" onClick={() => setCommandOpen(true)} aria-label="Go to a page"><LuSearch aria-hidden className="h-4 w-4" /><span>Go to…</span><kbd>Ctrl K</kbd></button>
              <span className={cx("app-send-mode", dryRun ? "is-safe" : "is-live")} title={dryRun ? "Sending is in dry-run mode: nothing is emailed" : "Live sending is on"}>{dryRun ? "Dry run" : "Live sending"}</span>
              <button type="button" className="app-chip" onClick={() => activeCount ? setCampaignPopupOpen(true) : router.push("/campaign-queue")} aria-label={`Running campaigns: ${activeCount ?? "unavailable"}`}>
                <span className={cx("status-dot", activeCount ? "is-running" : "")} />{activeCount ?? "—"} running
              </button>
              <details className="app-system-status">
                <summary title={configError || "Connected services"}><span className={cx("status-dot", configError ? "is-error" : config ? "is-connected" : "")} />{configError ? "Offline" : config ? "Services" : "Connecting"}<LuChevronDown aria-hidden className="h-3.5 w-3.5" /></summary>
                <div className="app-popover">
                  <p className="app-popover-title">Connected services</p>
                  {config?.integrations?.length ? config.integrations.map((item) => <IntegrationStatus key={item.key} name={item.name} ok={item.ok} label={item.label} detail={item.detail} checkKey={item.key === "osm" || item.key === "overture" ? item.key : undefined} />) : <p className="text-xs text-slate-500">Service status is unavailable.</p>}
                  {configError && <p className="mt-2 text-xs text-rose-700">{configError}</p>}
                </div>
              </details>
              <NotificationBell />
            </div>
          </header>

          <main className="app-content">
            {configError && <div role="alert" className="app-error"><strong>Backend unavailable</strong><span>{configError}</span></div>}
            <div key={pathname} className="app-route">{children}</div>
          </main>
        </div>

        <Modal open={commandOpen} title="Go to a page" onClose={() => { setCommandOpen(false); setCommandQuery(""); }}>
          <input autoFocus className="app-command-input" value={commandQuery} onChange={(event) => setCommandQuery(event.target.value)} placeholder="Search pages…" aria-label="Search pages" />
          <div className="app-command-results" role="listbox" aria-label="Pages">
            {matches.map((item) => { const ItemIcon = item.icon; return <Link key={item.href} href={item.href} role="option" aria-selected={pathname === item.href} onClick={() => { setCommandOpen(false); setCommandQuery(""); }}><ItemIcon aria-hidden className="h-4 w-4" /><span>{item.label}</span>{item.group !== item.label && <small>{item.group}</small>}</Link>; })}
            {!matches.length && <p className="px-2 py-3 text-sm text-slate-500">No matching page.</p>}
          </div>
        </Modal>
        <Modal open={campaignPopupOpen} title={`Running campaigns (${activeCount ?? "—"})`} onClose={() => setCampaignPopupOpen(false)}>
          {runningCampaigns === null ? <p role="status">Campaign status is unavailable.</p> : runningCampaigns.length ? <div className="space-y-2">{runningCampaigns.map((campaign) => <Link key={campaign.id} href="/campaign-queue" onClick={() => setCampaignPopupOpen(false)} className="block rounded-lg border border-slate-200 px-3 py-2.5 hover:bg-slate-50"><div className="flex items-center justify-between gap-2"><strong className="text-slate-900">{campaign.name || campaign.id}</strong><Badge value={campaign.status || "RUNNING"} /></div><p className="mt-1 text-xs text-slate-600">{campaign.jobs_processing} sending · {campaign.jobs_pending} queued · {campaign.accepted} accepted</p></Link>)}</div> : <p>No campaigns are running.</p>}
        </Modal>
      </div>
    </NotificationsProvider>
  );
}

const STAT_DEFS: Array<{ key: keyof NonNullable<ReturnType<typeof useAppState>["stats"]>; label: string; hint: string }> = [
  { key: "businesses_found", label: "Businesses", hint: "Saved" },
  { key: "emails_found", label: "With email", hint: "Any email found" },
  { key: "quality_leads", label: "Qualified", hint: "Relevant, usable email" },
  { key: "ready_to_send", label: "Not yet contacted", hint: "Qualified, no email sent" },
  { key: "emails_sent", label: "Emails sent", hint: "Accepted by the server" },
];

export function StatsRow() {
  const { stats, statsError } = useAppState();
  return <div>
    {statsError && <p role="alert" className="mb-3 text-sm text-rose-700">Could not load statistics: {statsError}</p>}
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5" data-testid="stats">{STAT_DEFS.map((item) => <Metric key={item.key} label={item.label} value={stats ? <AnimatedNumber value={stats[item.key]} /> : "–"} hint={item.hint} />)}</div>
  </div>;
}

export function JobPanel({ job, error, title }: { job: JobType | null; error?: string | null; title: string }) {
  const [showLog, setShowLog] = useState(false);
  if (!job && !error) return null;
  const running = job?.status === "running" || job?.status === "queued";
  const current = Math.max(0, job?.progress.current || 0);
  const total = Math.max(0, job?.progress.total || 0);
  return <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-card" data-testid="job-panel" aria-live="polite">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div className="flex items-center gap-2"><p className="text-sm font-semibold text-slate-900">{title}</p>{job && <Badge value={job.status} />}</div>
      {job?.logs?.length ? <button type="button" className="text-xs font-medium text-brand-700 hover:underline" onClick={() => setShowLog((value) => !value)}>{showLog ? "Hide" : "Show"} log ({job.logs.length})</button> : null}
    </div>
    {running && <><p className="mt-2 text-sm text-slate-600">{job?.progress.message || "Working…"}{total > 0 ? ` · ${current} of ${total}` : ""}</p><div className="mt-2"><ProgressBar current={current} total={total} /></div></>}
    {error && <p role="alert" className="mt-2 text-sm text-rose-700">{error}</p>}
    {job?.error && <p role="alert" className="mt-2 text-sm text-rose-700">{job.error}</p>}
    {showLog && <ol className="mt-3 max-h-48 overflow-auto rounded-lg bg-slate-50 p-3 font-mono text-xs text-slate-600">{job?.logs.map((item, index) => <li key={`${item.t}-${index}`}><time>{item.t}</time> · {item.msg}</li>)}</ol>}
  </section>;
}

function IntegrationStatus({ name, ok, label, detail, checkKey }: { name: string; ok: boolean; label?: string; detail?: string; checkKey?: "osm" | "overture" }) {
  const [checked, setChecked] = useState<{ ok: boolean; message: string } | null>(null);
  const [checking, setChecking] = useState(false);
  const runCheck = async () => {
    if (!checkKey) return;
    setChecking(true);
    try {
      const result = await api.checkIntegration(checkKey);
      setChecked({ ok: Boolean(result.live), message: result.check_detail || result.detail });
    } catch (error) {
      setChecked({ ok: false, message: error instanceof Error ? error.message : String(error) });
    } finally { setChecking(false); }
  };
  const good = checked ? checked.ok : ok;
  return <div className="app-integration" title={checked?.message || detail}>
    <span><span className={cx("status-dot", good ? "is-connected" : "is-error")} />{name}</span>
    <span className="flex items-center gap-2"><small>{checked ? checked.ok ? "Reachable" : "Connection error" : label || (ok ? "Configured" : "Not set")}</small>{checkKey && <button type="button" onClick={runCheck} disabled={checking}>{checking ? "Checking…" : "Test"}</button>}</span>
  </div>;
}
