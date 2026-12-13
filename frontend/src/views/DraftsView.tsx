"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { LuChevronLeft, LuChevronRight, LuExternalLink } from "react-icons/lu";
import { Alert, Badge, Button, Card, cx, inputCls, Modal, PageHeader, Spinner } from "@/components/ui";
import { DraftEditor } from "@/components/drafts";
import { api, ApiError } from "@/lib/api";
import { formatDate } from "@/lib/format";
import type { Draft, DraftStatus, Proposal, RecipientType, SenderAccount } from "@/lib/types";

const errMsg = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

type Filter = "review" | "approved" | "sent" | "failed" | "discarded" | "all";

const FILTERS: { id: Filter; label: string; statuses: DraftStatus[] | null }[] = [
  { id: "review", label: "To review", statuses: ["AWAITING_REVIEW", "DRAFT"] },
  { id: "approved", label: "Approved", statuses: ["APPROVED", "SENDING"] },
  { id: "sent", label: "Sent", statuses: ["SENT"] },
  { id: "failed", label: "Failed", statuses: ["FAILED"] },
  { id: "discarded", label: "Discarded", statuses: ["CANCELLED"] },
  { id: "all", label: "All", statuses: null },
];

const isFilter = (v: string | null): v is Filter => FILTERS.some((f) => f.id === v);

/** Facts about the business the draft was written from (never invented). */
function BusinessContext({ draft }: { draft: Draft }) {
  const c = draft.context || {};
  const place = [c.city, c.state].filter(Boolean).join(", ");
  const facts = c.verified_facts || [];
  const unknowns = c.unknowns || [];
  const rows: [string, string][] = [
    ["Category", c.industry || ""],
    ["Location", place],
    ["Website", draft.website || "None"],
    ["Recipient", draft.recipient_type_label || ""],
    ["Offer", draft.proposal_category || c.proposal_category || ""],
    ["Information", c.information_confidence ? c.information_confidence.toLowerCase() : ""],
  ].filter(([, v]) => v) as [string, string][];
  return (
    <div className="space-y-4 text-sm">
      <dl className="grid grid-cols-[6.5rem_1fr] gap-x-3 gap-y-1.5">
        {rows.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-slate-500">{k}</dt>
            <dd className="min-w-0 break-words text-slate-800">
              {k === "Website" && draft.website ? (
                <a href={/^https?:\/\//i.test(draft.website) ? draft.website : `https://${draft.website}`} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1 text-brand-700 hover:underline">
                  {draft.website.replace(/^https?:\/\//i, "").replace(/\/$/, "")}
                  <LuExternalLink aria-hidden className="h-3 w-3" />
                </a>
              ) : (
                v
              )}
            </dd>
          </div>
        ))}
      </dl>
      {facts.length > 0 && (
        <div>
          <p className="text-xs font-medium text-slate-500">Verified facts</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-700">
            {facts.map((f) => <li key={f}>{f}</li>)}
          </ul>
        </div>
      )}
      {unknowns.length > 0 && (
        <div>
          <p className="text-xs font-medium text-slate-500">Not known</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-600">
            {unknowns.map((f) => <li key={f}>{f}</li>)}
          </ul>
        </div>
      )}
    </div>
  );
}

export default function DraftsView() {
  const router = useRouter();
  const params = useSearchParams();
  const initialFilter = params.get("status");
  const [filter, setFilter] = useState<Filter>(isFilter(initialFilter) ? initialFilter : "review");
  const [campaign, setCampaign] = useState(params.get("campaign") || "");
  const [query, setQuery] = useState("");
  const [drafts, setDrafts] = useState<Draft[] | null>(null);
  const [selectedId, setSelectedId] = useState<number | null>(params.get("id") ? Number(params.get("id")) : null);
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");
  const [busy, setBusy] = useState("");
  const [editorId, setEditorId] = useState<number | null>(null);
  const [confirmDiscard, setConfirmDiscard] = useState<Draft | null>(null);
  const [accounts, setAccounts] = useState<SenderAccount[]>([]);
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [recipientTypes, setRecipientTypes] = useState<RecipientType[]>([]);
  const [campaignNames, setCampaignNames] = useState<Record<string, string>>({});

  useEffect(() => {
    Promise.all([api.accounts(), api.proposals(), api.recipientTypes()])
      .then(([a, p, t]) => {
        setAccounts(a.accounts);
        setProposals(p.proposals);
        setRecipientTypes(t.types);
      })
      .catch(() => {
        /* the editor still opens; it reports its own errors */
      });
    api
      .campaignQueue("all")
      .then((q) => setCampaignNames(Object.fromEntries(q.campaigns.map((c) => [c.id, c.name || c.id]))))
      .catch(() => {
        /* fall back to campaign ids */
      });
  }, []);

  const load = useCallback(async () => {
    try {
      const res = await api.drafts();
      setDrafts(res.drafts);
      setError("");
    } catch (e) {
      setError(errMsg(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // Keep filter, campaign and selection in the URL so refresh and back keep the place.
  useEffect(() => {
    const q = new URLSearchParams();
    if (filter !== "review") q.set("status", filter);
    if (campaign) q.set("campaign", campaign);
    if (selectedId) q.set("id", String(selectedId));
    const qs = q.toString();
    router.replace(`/drafts${qs ? `?${qs}` : ""}`, { scroll: false });
  }, [filter, campaign, selectedId, router]);

  const campaigns = useMemo(() => {
    const map = new Map<string, string>();
    (drafts || []).forEach((d) => {
      if (d.campaign_id) map.set(d.campaign_id, campaignNames[d.campaign_id] || d.campaign_id);
    });
    return [...map.entries()];
  }, [drafts, campaignNames]);

  const inCampaign = useMemo(
    () => (drafts || []).filter((d) => !campaign || d.campaign_id === campaign),
    [drafts, campaign],
  );

  const counts = useMemo(() => {
    const out: Record<Filter, number> = { review: 0, approved: 0, sent: 0, failed: 0, discarded: 0, all: inCampaign.length };
    for (const d of inCampaign) {
      for (const f of FILTERS) if (f.statuses?.includes(d.status)) out[f.id] += 1;
    }
    return out;
  }, [inCampaign]);

  const visible = useMemo(() => {
    const statuses = FILTERS.find((f) => f.id === filter)?.statuses;
    const q = query.trim().toLowerCase();
    return inCampaign.filter(
      (d) =>
        (!statuses || statuses.includes(d.status)) &&
        (!q || `${d.business_name} ${d.recipient_email} ${d.subject}`.toLowerCase().includes(q)),
    );
  }, [inCampaign, filter, query]);

  // Keep a valid selection: the first visible draft when the current one is filtered out.
  useEffect(() => {
    if (!drafts) return;
    if (!visible.some((d) => d.id === selectedId)) setSelectedId(visible[0]?.id ?? null);
  }, [visible, selectedId, drafts]);

  const index = visible.findIndex((d) => d.id === selectedId);
  const selected = index >= 0 ? visible[index] : null;
  const go = useCallback(
    (step: number) => {
      const next = visible[index + step];
      if (next) {
        setSelectedId(next.id);
        setActionError("");
      }
    },
    [visible, index],
  );

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (editorId || confirmDiscard || (t && /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName)) || t?.isContentEditable) return;
      if (e.key === "j" || e.key === "ArrowDown") { e.preventDefault(); go(1); }
      if (e.key === "k" || e.key === "ArrowUp") { e.preventDefault(); go(-1); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go, editorId, confirmDiscard]);

  const replace = (d: Draft) => setDrafts((prev) => (prev || []).map((x) => (x.id === d.id ? { ...x, ...d } : x)));

  const run = async (label: string, fn: () => Promise<Draft>) => {
    setBusy(label);
    setActionError("");
    try {
      replace(await fn());
    } catch (e) {
      setActionError(errMsg(e));
    } finally {
      setBusy("");
    }
  };

  const reviewable = selected && (selected.status === "AWAITING_REVIEW" || selected.status === "DRAFT");

  return (
    <>
      <PageHeader
        title="Email drafts"
        description="Review drafts. Approved emails are sent from the campaign queue."
      />

      {error && (
        <div className="mb-4">
          <Alert tone="error" title="Could not load drafts">{error}</Alert>
        </div>
      )}

      <div className="mb-4 flex flex-wrap items-center gap-3">
        <div className="flex flex-wrap gap-1 rounded-lg border border-slate-200 bg-white p-1" role="tablist" aria-label="Draft status">
          {FILTERS.map((f) => (
            <button
              key={f.id}
              role="tab"
              aria-selected={filter === f.id}
              onClick={() => setFilter(f.id)}
              className={cx(
                "inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium",
                filter === f.id ? "bg-brand-600 text-white" : "text-slate-600 hover:bg-slate-100 hover:text-slate-900",
              )}
            >
              {f.label}
              <span className={cx("tabular-nums text-xs", filter === f.id ? "text-white/80" : "text-slate-400")}>{counts[f.id]}</span>
            </button>
          ))}
        </div>
        {campaigns.length > 0 && (
          <select aria-label="Campaign" value={campaign} onChange={(e) => setCampaign(e.target.value)} className={cx(inputCls, "w-auto min-w-48")}>
            <option value="">All campaigns</option>
            {campaigns.map(([id, name]) => (
              <option key={id} value={id}>{name}</option>
            ))}
          </select>
        )}
        <input
          type="search"
          aria-label="Search drafts"
          placeholder="Search business, email or subject"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          className={cx(inputCls, "w-full sm:w-72")}
        />
      </div>

      {drafts === null && !error ? (
        <div className="flex items-center gap-2 py-10 text-sm text-slate-500"><Spinner className="h-4 w-4" /> Loading drafts…</div>
      ) : drafts && visible.length === 0 ? (
        <Card>
          <p className="text-sm text-slate-600">
            {drafts.length === 0 ? (
              <>No drafts yet. Select eligible businesses on <Link href="/discovery" className="font-medium text-brand-700 hover:underline">Prospects</Link> to write drafts.</>
            ) : (
              "No drafts match this filter."
            )}
          </p>
        </Card>
      ) : (
        <div className="grid gap-4 lg:grid-cols-[minmax(260px,340px)_minmax(0,1fr)]">
          <nav aria-label="Drafts" className="max-h-[calc(100vh-14rem)] overflow-y-auto rounded-xl border border-slate-200 bg-white">
            <ul className="divide-y divide-slate-100" data-testid="draft-list">
              {visible.map((d) => (
                <li key={d.id}>
                  <button
                    type="button"
                    onClick={() => { setSelectedId(d.id); setActionError(""); }}
                    aria-current={d.id === selectedId ? "true" : undefined}
                    className={cx(
                      "block w-full px-4 py-3 text-left",
                      d.id === selectedId ? "bg-brand-50 shadow-[inset_2px_0_0] shadow-brand-600" : "hover:bg-slate-50",
                    )}
                  >
                    <span className="flex items-center justify-between gap-2">
                      <span className="truncate text-sm font-medium text-slate-900">{d.business_name || d.recipient_email}</span>
                      <Badge value={d.status} />
                    </span>
                    <span className="mt-0.5 block truncate text-xs text-slate-500">{d.subject || "No subject"}</span>
                  </button>
                </li>
              ))}
            </ul>
          </nav>

          {selected && (
            <div className="min-w-0 space-y-4" data-testid="draft-reader">
              <section className="rounded-xl border border-slate-200 bg-white shadow-card">
                <header className="flex flex-wrap items-center gap-2 border-b border-slate-200 px-5 py-3">
                  <div className="flex items-center gap-1">
                    <Button variant="ghost" className="px-2" aria-label="Previous draft" disabled={index <= 0} onClick={() => go(-1)}>
                      <LuChevronLeft aria-hidden className="h-4 w-4" />
                    </Button>
                    <span className="text-xs tabular-nums text-slate-500">{index + 1} of {visible.length}</span>
                    <Button variant="ghost" className="px-2" aria-label="Next draft" disabled={index >= visible.length - 1} onClick={() => go(1)}>
                      <LuChevronRight aria-hidden className="h-4 w-4" />
                    </Button>
                  </div>
                  <div className="ml-auto flex flex-wrap items-center gap-2">
                    {selected.status !== "SENT" && selected.status !== "SENDING" && selected.status !== "CANCELLED" && (
                      <Button variant="secondary" onClick={() => setEditorId(selected.id)}>Edit</Button>
                    )}
                    {reviewable && (
                      <>
                        <Button variant="secondary" onClick={() => setConfirmDiscard(selected)} disabled={!!busy}>Discard</Button>
                        <Button loading={busy === "approve"} onClick={() => void run("approve", () => api.approveDraft(selected.id))}>Approve</Button>
                      </>
                    )}
                    {(selected.status === "CANCELLED" || selected.status === "FAILED") && (
                      <Button variant="secondary" loading={busy === "reopen"} onClick={() => void run("reopen", () => api.reopenDraft(selected.id))}>
                        {selected.status === "CANCELLED" ? "Restore" : "Review again"}
                      </Button>
                    )}
                  </div>
                </header>

                <div className="space-y-4 px-5 py-4">
                  {actionError && <Alert tone="error">{actionError}</Alert>}
                  {selected.status === "FAILED" && selected.error && <Alert tone="error" title="Sending failed">{selected.error}</Alert>}
                  {selected.context?.low_information_warning && <Alert tone="warning">{selected.context.low_information_warning}</Alert>}
                  {(selected.problems || []).map((p) => <Alert key={p} tone="warning">{p}</Alert>)}
                  {selected.status === "APPROVED" && (
                    <Alert tone="success">
                      Approved. Send it from the{" "}
                      <Link className="font-medium underline" href={selected.campaign_id ? `/campaign-queue?campaign=${encodeURIComponent(selected.campaign_id)}` : "/campaign-queue"}>campaign queue</Link>.
                    </Alert>
                  )}

                  <div>
                    <h2 className="text-lg font-semibold text-slate-900" data-testid="draft-subject">{selected.subject || "No subject"}</h2>
                    <p className="mt-1 text-sm text-slate-500">
                      To {selected.recipient_name ? `${selected.recipient_name} <${selected.recipient_email}>` : selected.recipient_email}
                      {" · "}{selected.business_name}
                      {selected.edited ? " · edited" : ""}
                    </p>
                  </div>
                  <div className="whitespace-pre-wrap break-words border-t border-slate-100 pt-4 text-[15px] leading-7 text-slate-800" data-testid="draft-body">
                    {selected.body}
                  </div>
                  <p className="border-t border-slate-100 pt-3 text-xs text-slate-500">
                    Created {formatDate(selected.created_at)}
                    {selected.approved_at ? ` · approved ${formatDate(selected.approved_at)}` : ""}
                    {selected.sent_at ? ` · sent ${formatDate(selected.sent_at)}` : ""}
                  </p>
                </div>
              </section>

              <Card title="Business">
                <BusinessContext draft={selected} />
              </Card>
            </div>
          )}
        </div>
      )}

      <DraftEditor
        draftId={editorId}
        onClose={() => setEditorId(null)}
        onChanged={() => void load()}
        onSendNow={() => setEditorId(null)}
        showSendNow={false}
        accounts={accounts}
        proposals={proposals}
        recipientTypes={recipientTypes}
      />

      <Modal
        open={!!confirmDiscard}
        onClose={() => setConfirmDiscard(null)}
        title="Discard this draft?"
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmDiscard(null)}>Keep</Button>
            <Button
              variant="danger"
              loading={busy === "discard"}
              onClick={() => {
                const d = confirmDiscard;
                setConfirmDiscard(null);
                if (d) void run("discard", () => api.cancelDraft(d.id));
              }}
            >
              Discard
            </Button>
          </>
        }
      >
        <p className="text-sm text-slate-600">It will not be sent. You can restore it from the Discarded filter.</p>
      </Modal>
    </>
  );
}
