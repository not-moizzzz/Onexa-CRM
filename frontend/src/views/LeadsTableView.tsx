"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import type { Column } from "@/components/DataTable";
import { DataTable } from "@/components/DataTable";
import { ExportControls } from "@/components/ExportControls";
import { LeadDrawer, leadColumns } from "@/components/leads";
import { StatsRow } from "@/components/shell";
import { Alert, Button, Card, cx, PageHeader } from "@/components/ui";
import { useAppState } from "@/lib/app-state";
import { api, ApiError } from "@/lib/api";
import type { EmailLogRow, ExportScope, Lead } from "@/lib/types";

interface Tab {
  id: string;
  label: string;
  load: () => Promise<{ leads: Lead[] }>;
  empty: ReactNode;
}

const QUALIFIED_TABS: Tab[] = [
  {
    id: "qualified",
    label: "Qualified",
    load: api.qualifiedLeads,
    empty: (
      <>
        No qualified leads yet (lead score ≥ 40). Run{" "}
        <Link className="text-brand-700 underline" href="/qualify">
          QUALIFY LEADS
        </Link>{" "}
        after finding businesses.
      </>
    ),
  },
  { id: "sendable", label: "Ready to send", load: api.sendableLeads, empty: "No leads currently pass all sending rules." },
  { id: "review", label: "Review", load: () => api.leads("REVIEW"), empty: "No leads in REVIEW (score 60–79)." },
  { id: "rejected", label: "Rejected", load: () => api.leads("REJECTED"), empty: "No REJECTED leads." },
  { id: "sent", label: "Sent", load: () => api.leads("SENT"), empty: "No leads have been emailed yet." },
  { id: "all", label: "All", load: () => api.leads(), empty: "No leads found yet. Use FIND BUSINESSES to start." },
];

const ALL_TABS: Tab[] = [
  { id: "all", label: "All", load: () => api.leads(), empty: "No leads found yet. Use FIND BUSINESSES to start." },
  QUALIFIED_TABS[0],
  QUALIFIED_TABS[2],
  QUALIFIED_TABS[3],
  { id: "new", label: "New", load: () => api.leads("NEW"), empty: "No NEW (unqualified) leads." },
  QUALIFIED_TABS[4],
];

export default function LeadsTableView({ mode }: { mode: "qualified" | "all" }) {
  const { dataVersion, refreshStats } = useAppState();
  const tabs = mode === "qualified" ? QUALIFIED_TABS : ALL_TABS;
  const [tab, setTab] = useState(tabs[0].id);
  const [rows, setRows] = useState<Lead[]>([]);
  const [log, setLog] = useState<EmailLogRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<Set<string | number>>(new Set());
  const [detail, setDetail] = useState<Lead | null>(null);

  const current = tabs.find((t) => t.id === tab) || tabs[0];

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [r, h] = await Promise.all([current.load(), api.history()]);
      setRows(r.leads);
      setLog(h.log);
      setError(null);
    } catch (e) {
      setRows([]);
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [current]);

  useEffect(() => {
    load();
    refreshStats();
  }, [load, dataVersion, refreshStats]);

  useEffect(() => setSelected(new Set()), [tab]);

  // Latest generated email (dry run or sent) per email address.
  const generated = useMemo(() => {
    const m = new Map<string, EmailLogRow>();
    for (const row of log) {
      const k = (row.email || "").toLowerCase();
      if (k && row.subject && !m.has(k)) m.set(k, row); // log is newest first
    }
    return m;
  }, [log]);

  const columns = useMemo<Column<Lead>[]>(() => {
    const extra: Column<Lead>[] = [
      {
        key: "_generated_subject",
        header: "Generated Subject",
        hidden: mode !== "qualified",
        value: (l) => generated.get((l.email || "").toLowerCase())?.subject || "",
        render: (l) => {
          const g = generated.get((l.email || "").toLowerCase());
          return g ? (
            <span className="line-clamp-2 text-xs" title={g.body}>
              {g.subject}
            </span>
          ) : (
            <span className="text-slate-400">—</span>
          );
        },
      },
    ];
    const primary =
      mode === "qualified"
        ? ["business_name", "website", "email", "email_status", "lead_score", "lead_status", "ai_analysis", "email_sent"]
        : ["id", "business_name", "website", "email", "email_status", "lead_score", "lead_status", "email_sent", "city", "state", "industry"];
    return leadColumns({ primary, extra });
  }, [generated, mode]);

  const exportScope: ExportScope = mode === "qualified" ? (tab === "sendable" ? "sendable" : tab === "sent" ? "sent" : tab === "all" ? "all" : "qualified") : "all";
  const selectedIds = [...selected].map(Number).filter((n) => !Number.isNaN(n));
  const detailGen = detail ? generated.get((detail.email || "").toLowerCase()) : undefined;

  return (
    <>
      <PageHeader
        title={mode === "qualified" ? "Qualified Leads" : "All Leads"}
        description={
          mode === "qualified"
            ? "Leads the scoring rules marked QUALIFIED (score ≥ 40), with verification, AI analysis, last generated email and sending status."
            : "Every lead in the database, ordered by lead score (the table shown under “Qualified Leads” in the original Streamlit app)."
        }
        actions={
          <Button variant="secondary" onClick={load} loading={loading}>
            Refresh
          </Button>
        }
      />
      <StatsRow />

      <Card className="mt-6" title="Export to Excel" description="Generates the .xlsx on the server with pandas + openpyxl and downloads it.">
        <ExportControls key={exportScope} defaultScope={exportScope} selectedIds={selectedIds} />
      </Card>

      <Card className="mt-6">
        <div className="mb-4 flex flex-wrap gap-1 border-b border-slate-200" role="tablist">
          {tabs.map((t) => (
            <button
              key={t.id}
              role="tab"
              aria-selected={t.id === tab}
              onClick={() => setTab(t.id)}
              className={cx(
                "-mb-px border-b-2 px-3 py-2 text-sm font-medium",
                t.id === tab ? "border-brand-600 text-brand-700" : "border-transparent text-slate-500 hover:text-slate-800",
              )}
            >
              {t.label}
              {t.id === tab && !loading && <span className="ml-1.5 rounded-full bg-slate-100 px-1.5 text-xs text-slate-600">{rows.length}</span>}
            </button>
          ))}
        </div>

        {tab === "sendable" && (
          <div className="mb-4">
            <Alert tone="info">
              Sending rules: has an email · email status VALID or VERIFIED · lead status QUALIFIED or READY · not already emailed. At most 10 per run.
            </Alert>
          </div>
        )}

        <DataTable
          testId="leads-table"
          columns={columns}
          rows={rows}
          rowKey={(l, i) => l.id ?? `row-${i}`}
          loading={loading}
          error={error ? `Could not load leads: ${error}` : null}
          emptyMessage={current.empty}
          selectable
          selected={selected}
          onSelectedChange={setSelected}
          onRowClick={setDetail}
          searchPlaceholder="Search business, email, city…"
        />
      </Card>

      <LeadDrawer lead={detail} onClose={() => setDetail(null)} generated={detailGen ?? null} />
    </>
  );
}
