"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { DataTable } from "@/components/DataTable";
import { LeadDrawer, leadColumns } from "@/components/leads";
import { StatsRow } from "@/components/shell";
import { Badge, Button, Card, Modal, PageHeader } from "@/components/ui";
import { useAppState } from "@/lib/app-state";
import { api, ApiError } from "@/lib/api";
import type { EmailLogRow, History, Lead } from "@/lib/types";
import { formatDate } from "@/lib/format";

export default function HistoryView() {
  const { dataVersion } = useAppState();
  const [data, setData] = useState<History | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [campaign, setCampaign] = useState<string>("");
  const [openRow, setOpenRow] = useState<EmailLogRow | null>(null);
  const [detail, setDetail] = useState<Lead | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setData(await api.history());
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

  return (
    <>
      <PageHeader
        title="Sending History"
        description="Every campaign run, the emails generated in it (dry run, sent or failed), and all leads marked as emailed."
        actions={
          <Button variant="secondary" onClick={load} loading={loading}>
            Refresh
          </Button>
        }
      />
      <StatsRow />

      <Card className="mt-6" title="Campaigns" description="Campaigns sent before the migration are recovered from the leads table (campaign_id / sent_at).">
        <DataTable
          testId="campaigns-table"
          columns={[
            { key: "campaign_id", header: "Campaign", render: (c) => <span className="font-medium text-slate-900">{c.campaign_id}</span> },
            { key: "started_at", header: "Started", render: (c) => formatDate(c.started_at) },
            { key: "sent", header: "Sent" },
            { key: "dry_run", header: "Dry Run" },
            { key: "failed", header: "Failed" },
            { key: "total", header: "Total" },
            { key: "source", header: "Source", render: (c) => (c.source === "leads" ? "leads table (pre-migration)" : "email log") },
          ]}
          rows={data?.campaigns || []}
          rowKey={(c) => c.campaign_id}
          loading={loading}
          error={error}
          onRowClick={(c) => setCampaign(c.campaign_id === campaign ? "" : c.campaign_id)}
          emptyMessage="No campaigns yet."
          searchable={false}
        />
        <p className="mt-2 text-xs text-slate-500">Click a campaign to filter the email log below.</p>
      </Card>

      <Card
        className="mt-6"
        title={campaign ? `Email log — ${campaign}` : "Email log"}
        actions={campaign && <Button variant="ghost" onClick={() => setCampaign("")}>Show all</Button>}
      >
        <DataTable<EmailLogRow>
          testId="email-log-table"
          columns={[
            { key: "created_at", header: "Time", render: (r) => formatDate(r.created_at) },
            { key: "campaign_id", header: "Campaign" },
            { key: "business_name", header: "Business" },
            { key: "email", header: "Email" },
            { key: "subject", header: "Subject" },
            { key: "status", header: "Status", render: (r) => <Badge value={r.status} title={r.error || r.status} /> },
            { key: "dry_run", header: "Mode", render: (r) => (r.dry_run ? "Dry run" : "Live") },
          ]}
          rows={log}
          rowKey={(r) => r.id}
          loading={loading}
          onRowClick={setOpenRow}
          emptyMessage="No emails have been generated through the new backend yet."
        />
      </Card>

      <Card className="mt-6" title={`Emailed leads (${data?.sent_leads.length ?? 0})`} description="Leads with email_sent = 1.">
        <DataTable
          testId="sent-leads-table"
          columns={leadColumns({ primary: ["business_name", "email", "lead_status", "email_status", "campaign_id", "sent_at"] })}
          rows={data?.sent_leads || []}
          rowKey={(l, i) => l.id ?? i}
          loading={loading}
          onRowClick={setDetail}
          emptyMessage="No leads have been emailed yet."
        />
      </Card>

      <Modal open={!!openRow} title={openRow?.subject || "(no subject generated)"} onClose={() => setOpenRow(null)}>
        <p className="mb-2 text-xs text-slate-500">
          {openRow?.business_name} · {openRow?.email} · <Badge value={openRow?.status} />
        </p>
        <pre className="max-h-[55vh] overflow-auto whitespace-pre-wrap font-sans">{openRow?.body || openRow?.error}</pre>
      </Modal>

      <LeadDrawer lead={detail} onClose={() => setDetail(null)} />
    </>
  );
}
