"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { DataTable } from "@/components/DataTable";
import { Badge, Button, Card, Modal, PageHeader } from "@/components/ui";
import { useAppState } from "@/lib/app-state";
import { api, ApiError } from "@/lib/api";
import type { CampaignSummary, DeliverabilityStats, EmailLogRow, History } from "@/lib/types";
import { formatDate } from "@/lib/format";

const KIND_LABELS: Record<string, string> = {
  bulk: "Campaign",
  website: "Website outreach",
  manual: "Manual emails",
};

function n(c: CampaignSummary, ...statuses: string[]) {
  return statuses.reduce((sum, s) => sum + (c.drafts?.[s as keyof CampaignSummary["drafts"]] || 0), 0);
}

export default function HistoryView() {
  const { dataVersion } = useAppState();
  const [data, setData] = useState<History | null>(null);
  const [deliv, setDeliv] = useState<DeliverabilityStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [campaign, setCampaign] = useState<string>("");
  const [openRow, setOpenRow] = useState<EmailLogRow | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [h, d] = await Promise.all([api.history(), api.deliverability()]);
      setData(h);
      setDeliv(d);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load, dataVersion]);

  const log = useMemo(() => (data?.log || []).filter((r) => !campaign || r.campaign_id === campaign), [data, campaign]);
  const selected = data?.campaigns.find((c) => c.campaign_id === campaign);

  return (
    <>
      <PageHeader
        title="Campaign History"
        description="Every campaign with its emails: still being prepared, ready, sent, failed or practised in a dry run."
        actions={
          <Button variant="secondary" onClick={load} loading={loading}>
            Refresh
          </Button>
        }
      />

      <Card title="Campaigns" description="Click a campaign to see its emails below.">
        <DataTable<CampaignSummary>
          testId="campaigns-table"
          columns={[
            {
              key: "name",
              header: "Campaign",
              render: (c) => (
                <div className="min-w-0">
                  <p className="font-medium text-slate-900">{c.name || c.campaign_id}</p>
                  <p className="text-xs text-slate-500">{c.campaign_id}</p>
                </div>
              ),
            },
            { key: "kind", header: "Type", render: (c) => KIND_LABELS[c.kind] || c.kind },
            { key: "proposal_category", header: "Proposal", render: (c) => c.proposal_category || <span className="text-slate-400">{c.kind === "bulk" ? "per lead" : "chosen per email"}</span> },
            { key: "started_at", header: "Started", render: (c) => formatDate(c.started_at) },
            { key: "ready", header: "Ready", value: (c) => n(c, "APPROVED"), render: (c) => n(c, "APPROVED") || "—" },
            { key: "attention", header: "Needs attention", value: (c) => n(c, "AWAITING_REVIEW", "DRAFT"), render: (c) => n(c, "AWAITING_REVIEW", "DRAFT") || "—" },
            { key: "sent", header: "Sent", render: (c) => (c.sent ? <Badge value={`${c.sent} Sent`} /> : "—") },
            { key: "failed", header: "Failed", render: (c) => (c.failed ? <Badge value={`FAILED ${c.failed}`} /> : "—") },
            {
              key: "paused",
              header: "Safety",
              render: (c) =>
                c.paused ? (
                  <Badge value="PAUSED" title={c.pause_reason || "Paused"} />
                ) : (
                  <span className="text-slate-400">—</span>
                ),
            },
            { key: "dry_run", header: "Dry runs", render: (c) => c.dry_run || "—" },
          ]}
          rows={data?.campaigns || []}
          rowKey={(c) => c.campaign_id}
          loading={loading}
          error={error}
          onRowClick={(c) => setCampaign(c.campaign_id === campaign ? "" : c.campaign_id)}
          emptyMessage="No campaigns yet."
          searchable={false}
        />
      </Card>

      {deliv && <DeliverabilityCard d={deliv} />}

      <Card
        className="mt-6"
        title={selected ? `Emails — ${selected.name || selected.campaign_id}` : "All emails"}
        description="Every send attempt and dry run. Emails that were written but not sent yet are on the Campaigns page."
        actions={
          <>
            {selected && (
              <Link href="/campaigns" className="text-sm font-medium text-brand-700 hover:underline">
                Open in Campaigns →
              </Link>
            )}
            {campaign && (
              <Button variant="ghost" onClick={() => setCampaign("")}>
                Show all
              </Button>
            )}
          </>
        }
      >
        <DataTable<EmailLogRow>
          testId="email-log-table"
          columns={[
            { key: "created_at", header: "Time", render: (r) => formatDate(r.created_at) },
            { key: "business_name", header: "Business" },
            { key: "email", header: "Email" },
            { key: "subject", header: "Subject" },
            { key: "status", header: "Status", render: (r) => <Badge value={r.status} title={r.error || r.status} /> },
            { key: "dry_run", header: "Mode", render: (r) => (r.dry_run ? "Dry run" : "Live") },
            { key: "campaign_id", header: "Campaign", hidden: !!campaign },
          ]}
          rows={log}
          rowKey={(r) => r.id}
          loading={loading}
          onRowClick={setOpenRow}
          emptyMessage={campaign ? "Nothing has been sent or dry-run in this campaign yet." : "No emails have been sent yet."}
        />
      </Card>

      <Modal open={!!openRow} title={openRow?.subject || "(no subject generated)"} onClose={() => setOpenRow(null)}>
        <p className="mb-2 text-xs text-slate-500">
          {openRow?.business_name} · {openRow?.email} · <Badge value={openRow?.status} />
        </p>
        <pre className="max-h-[55vh] overflow-auto whitespace-pre-wrap font-sans">{openRow?.body || openRow?.error}</pre>
      </Modal>
    </>
  );
}

function DeliverabilityCard({ d }: { d: DeliverabilityStats }) {
  const stat = (label: string, value: string | number, hint?: string) => (
    <div className="rounded-lg border border-slate-200 px-3 py-2">
      <p className="text-[11px] font-medium uppercase tracking-wide text-slate-500">{label}</p>
      <p className="mt-0.5 font-semibold text-slate-800">{value}</p>
      {hint && <p className="text-[11px] text-slate-500">{hint}</p>}
    </div>
  );
  return (
    <Card
      className="mt-6"
      title="Deliverability"
      description="What the mail server actually accepted today, and the safety signals around it. SMTP cannot see spam complaints, so none are invented here."
    >
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
        {stat("Sent today", d.sent_today)}
        {stat("Failed today", d.failed_today)}
        {stat("Permanent bounces", d.permanent_bounces_today, `${d.permanent_bounces} all time`)}
        {stat("Bounce rate", `${d.bounce_rate}%`, "of accepted sends")}
        {stat("Unsubscribes", d.unsubscribes)}
        {stat("Suppressed addresses", d.suppressed_addresses)}
        {stat("Paused accounts", d.paused_accounts)}
        {stat("Paused campaigns", d.paused_campaigns)}
      </div>
      <p className="mt-3 text-xs text-slate-500">{d.thresholds.note}</p>
    </Card>
  );
}
