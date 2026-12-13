"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { LuArrowRight } from "react-icons/lu";
import { Alert, Badge, Card, cx, LinkButton, PageHeader, Spinner } from "@/components/ui";
import { ExportControls } from "@/components/ExportControls";
import { useAppState } from "@/lib/app-state";
import { api, ApiError } from "@/lib/api";
import type { Dashboard, DashboardCampaign } from "@/lib/types";
import { formatDate } from "@/lib/format";
import { useAuth } from "@/components/auth-provider";
import { displayName, useNotifications } from "@/components/notifications";

/** One state per campaign, using the same order the queue page uses. */
export function campaignState(c: DashboardCampaign): string {
  if (c.cancelled) return "CANCELLED";
  if (c.paused) return "PAUSED";
  if (c.jobs_pending > 0) return "SENDING";
  if (c.drafts_review > 0) return "AWAITING_REVIEW";
  if (c.drafts_ready > 0) return "APPROVED";
  if (c.accepted > 0 && c.failed === 0) return "COMPLETED";
  if (c.failed > 0) return "FAILED";
  return "DRAFT";
}

type NextStep = { href: string; label: string; count: number; tone?: "bad" };

function nextSteps(d: Dashboard): NextStep[] {
  const eligible = d.leads.eligible_with_website + d.leads.eligible_without_website;
  const steps: NextStep[] = [
    { href: "/drafts", label: "Drafts to review", count: d.drafts.awaiting_review },
    { href: "/campaign-queue", label: "Approved drafts not sent yet", count: d.drafts.approved },
    { href: "/campaign-queue", label: "Emails that failed to send", count: d.drafts.failed, tone: "bad" },
    { href: "/discovery", label: "Eligible leads", count: eligible },
  ];
  return steps.filter((s) => s.count > 0);
}

function Row({ label, value, tone }: { label: string; value: ReactNode; tone?: "bad" | "muted" }) {
  return (
    <div className="flex items-center justify-between gap-3 py-2">
      <dt className="text-sm text-slate-600">{label}</dt>
      <dd className={cx("text-sm font-semibold tabular-nums", tone === "bad" ? "text-red-700" : tone === "muted" ? "text-slate-500" : "text-slate-900")}>{value}</dd>
    </div>
  );
}

function OpenLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link href={href} className="inline-flex items-center gap-1 text-sm font-medium text-brand-700 hover:underline">
      {children}
      <LuArrowRight aria-hidden className="h-3.5 w-3.5" />
    </Link>
  );
}

export default function DashboardView() {
  const { config, dataVersion } = useAppState();
  const { user } = useAuth();
  const { pending, openPanel } = useNotifications();
  const [data, setData] = useState<Dashboard | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dismissedRequest, setDismissedRequest] = useState<number | null>(null);

  const latestRequest = user?.role === "admin" ? pending[0] : undefined;

  // Remember a dismissal for this specific request so the popup does not
  // reappear on every render or reload within the session.
  useEffect(() => {
    if (!latestRequest) return;
    try {
      if (sessionStorage.getItem(`cubix.regpopup.${latestRequest.id}`) === "1") {
        setDismissedRequest(latestRequest.id);
      }
    } catch {
      /* storage unavailable — show it */
    }
  }, [latestRequest]);

  const dismissPopup = (id: number) => {
    setDismissedRequest(id);
    try {
      sessionStorage.setItem(`cubix.regpopup.${id}`, "1");
    } catch {
      /* ignore */
    }
  };

  const showPopup =
    !!latestRequest && dismissedRequest !== latestRequest.id;

  useEffect(() => {
    api
      .dashboard()
      .then((d) => {
        setData(d);
        setError(null);
      })
      .catch((e) => setError(e instanceof ApiError ? e.message : String(e)));
  }, [dataVersion]);

  const steps = data ? nextSteps(data) : [];
  const noLeads = !!data && data.leads.eligible_with_website + data.leads.eligible_without_website + data.leads.not_eligible + data.leads.discarded === 0;

  return (
    <>
      {showPopup && latestRequest && (
        <div
          role="status"
          data-testid="registration-popup"
          className="fixed bottom-4 right-4 z-40 w-[min(22rem,calc(100vw-2rem))] animate-fade-up rounded-2xl border border-slate-200 bg-white p-4 shadow-lift"
        >
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <p className="text-xs font-semibold uppercase tracking-wider text-emerald-800">
                New registration request
              </p>
              <p className="mt-1 truncate font-semibold text-brand-900">
                {displayName(latestRequest)}
              </p>
              <p className="truncate text-xs text-slate-500">@{latestRequest.username}</p>
              <p className="mt-1 text-xs text-slate-400">
                {formatDate(latestRequest.created_at)}
                {pending.length > 1 ? ` · ${pending.length} pending` : ""}
              </p>
            </div>
            <button
              type="button"
              onClick={() => dismissPopup(latestRequest.id)}
              aria-label="Dismiss notification"
              data-testid="dismiss-registration-popup"
              className="shrink-0 rounded p-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600"
            >
              ✕
            </button>
          </div>
          <div className="mt-3 flex gap-2">
            <button
              type="button"
              data-testid="view-registration-request"
              onClick={() => {
                dismissPopup(latestRequest.id);
                openPanel();
              }}
              className="inline-flex flex-1 items-center justify-center rounded-lg bg-brand-700 px-3 py-2 text-sm font-semibold text-white transition hover:bg-brand-800"
            >
              View Request
            </button>
            <button
              type="button"
              onClick={() => dismissPopup(latestRequest.id)}
              className="rounded-lg px-3 py-2 text-sm font-medium text-slate-600 ring-1 ring-inset ring-slate-300 transition hover:bg-slate-50"
            >
              Later
            </button>
          </div>
        </div>
      )}

      <PageHeader title="Overview" actions={<LinkButton href="/leads" variant="primary">Find businesses</LinkButton>} />

      {error && (
        <div className="mb-6">
          <Alert tone="error" title="Could not load the overview">
            {error}
          </Alert>
        </div>
      )}

      {config && !config.configured.foursquare && (
        <div className="mb-6">
          <Alert tone="warning" title="Foursquare key missing">
            Business search will fail until FOURSQUARE_API_KEY is set in the backend .env file.
          </Alert>
        </div>
      )}

      {!data && !error ? (
        <div className="flex items-center gap-2 py-10 text-sm text-slate-500">
          <Spinner className="h-4 w-4" /> Loading…
        </div>
      ) : data ? (
        <div className="space-y-6">
          <Card title="Next steps">
            {noLeads ? (
              <div className="flex flex-wrap items-center justify-between gap-3">
                <p className="text-sm text-slate-600">No businesses saved yet.</p>
                <OpenLink href="/leads">Find businesses</OpenLink>
              </div>
            ) : steps.length === 0 ? (
              <p className="text-sm text-slate-600">Nothing needs attention.</p>
            ) : (
              <ul className="-my-2 divide-y divide-slate-100" data-testid="next-steps">
                {steps.map((s) => (
                  <li key={s.label}>
                    <Link href={s.href} className="group flex items-center gap-3 py-2.5">
                      <span className={cx("min-w-10 text-lg font-semibold tabular-nums", s.tone === "bad" ? "text-red-700" : "text-slate-900")}>{s.count}</span>
                      <span className="flex-1 text-sm text-slate-700">{s.label}</span>
                      <LuArrowRight aria-hidden className="h-4 w-4 text-slate-400 transition group-hover:text-brand-600" />
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <div className="grid gap-6 lg:grid-cols-3">
            <Card title="Leads" actions={<OpenLink href="/discovery">Prospects</OpenLink>}>
              <dl className="-my-2 divide-y divide-slate-100" data-testid="dashboard-leads">
                <Row label="Eligible, with website" value={data.leads.eligible_with_website} />
                <Row label="Eligible, without website" value={data.leads.eligible_without_website} />
                <Row label="Not eligible" value={data.leads.not_eligible} tone="muted" />
                <Row label="Discarded" value={data.leads.discarded} tone="muted" />
                <Row label="Already contacted" value={data.leads.contacted} tone="muted" />
              </dl>
            </Card>
            <Card title="Email drafts" actions={<OpenLink href="/drafts">Drafts</OpenLink>}>
              <dl className="-my-2 divide-y divide-slate-100" data-testid="dashboard-drafts">
                <Row label="Awaiting review" value={data.drafts.awaiting_review} />
                <Row label="Approved" value={data.drafts.approved} />
                <Row label="Sending" value={data.drafts.sending} />
                <Row label="Sent" value={data.drafts.sent} />
                <Row label="Failed" value={data.drafts.failed} tone={data.drafts.failed ? "bad" : undefined} />
              </dl>
            </Card>
            <Card title="Campaigns" actions={<OpenLink href="/campaign-queue">Queue</OpenLink>}>
              <dl className="-my-2 divide-y divide-slate-100" data-testid="dashboard-campaigns">
                <Row label="Active" value={data.campaigns.active} />
                <Row label="Emails queued" value={data.campaigns.queued_emails} />
                <Row label="Sent in the last 7 days" value={data.campaigns.sent_last_7_days} />
                <Row label="All campaigns" value={data.campaigns.total} tone="muted" />
              </dl>
            </Card>
          </div>

          <Card title="Recent campaigns" actions={<OpenLink href="/history">History</OpenLink>} bodyClassName="p-0">
            {data.campaigns.recent.length === 0 ? (
              <p className="px-5 py-4 text-sm text-slate-500">No campaigns yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="bg-slate-50 text-left text-xs text-slate-500">
                    <tr>
                      <th className="px-5 py-2 font-medium">Campaign</th>
                      <th className="px-3 py-2 font-medium">Status</th>
                      <th className="px-3 py-2 text-right font-medium">To review</th>
                      <th className="px-3 py-2 text-right font-medium">Approved</th>
                      <th className="px-3 py-2 text-right font-medium">Sent</th>
                      <th className="px-5 py-2 text-right font-medium">Failed</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {data.campaigns.recent.map((c) => (
                      <tr key={c.id}>
                        <td className="px-5 py-2.5">
                          <Link href={`/campaign-queue?campaign=${encodeURIComponent(c.id)}`} className="font-medium text-slate-900 hover:text-brand-700 hover:underline">
                            {c.name}
                          </Link>
                          <p className="text-xs text-slate-500">{formatDate(c.created_at)}</p>
                        </td>
                        <td className="px-3 py-2.5"><Badge value={campaignState(c)} /></td>
                        <td className="px-3 py-2.5 text-right tabular-nums">{c.drafts_review}</td>
                        <td className="px-3 py-2.5 text-right tabular-nums">{c.drafts_ready}</td>
                        <td className="px-3 py-2.5 text-right tabular-nums">{c.accepted}</td>
                        <td className={cx("px-5 py-2.5 text-right tabular-nums", c.failed ? "text-red-700" : "")}>{c.failed}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <Card title="Export" description="Download leads as an Excel file.">
            <ExportControls />
          </Card>
        </div>
      ) : null}
    </>
  );
}
