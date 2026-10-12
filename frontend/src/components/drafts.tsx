"use client";

import { useCallback, useEffect, useState } from "react";
import { Alert, Badge, Button, cx, Field, inputCls, Modal } from "./ui";
import { api, ApiError } from "@/lib/api";
import type { DraftPatch } from "@/lib/api";
import { formatDate, websiteHref } from "@/lib/format";
import type { Draft, DraftPreview, Proposal, RecipientType, SenderAccount } from "@/lib/types";

export const FIT_LABELS: Record<string, string> = {
  customer: "Likely customer",
  partner: "Possible partner",
  competitor: "Possible competitor",
  uncertain: "Fit uncertain",
};

const SOURCE_LABELS: Record<string, string> = {
  user: "chosen by you",
  rule: "from the email address / job title",
  ai: "suggested by AI",
  default: "default, not confirmed",
};

export function ContactBadge({ state }: { state?: string }) {
  return <Badge value={state === "previously_contacted" ? "PREVIOUSLY CONTACTED" : "NEW CONTACT"} />;
}

export function FitBadge({ fit }: { fit?: string | null }) {
  if (!fit) return <span className="text-slate-400">—</span>;
  return <Badge value={fit} title={FIT_LABELS[fit]} />;
}

export function accountLabel(a: SenderAccount) {
  return `${a.label}${a.from_email && a.label !== a.from_email ? ` (${a.from_email})` : ""}`;
}

const errMsg = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

type Tab = "edit" | "preview" | "original";

/**
 * Review one draft: see who it goes to and why, edit subject/body,
 * regenerate or ask for an alternative, preview the final message,
 * approve, send now, or cancel. Edits only affect this draft.
 */
export function DraftEditor({
  draftId,
  onClose,
  onChanged,
  onSendNow,
  accounts,
  proposals,
  recipientTypes,
}: {
  draftId: number | null;
  onClose: () => void;
  onChanged: () => void;
  onSendNow: (draft: Draft) => void;
  accounts: SenderAccount[];
  proposals: Proposal[];
  recipientTypes: RecipientType[];
}) {
  const [draft, setDraft] = useState<Draft | null>(null);
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [tab, setTab] = useState<Tab>("edit");
  const [preview, setPreview] = useState<DraftPreview | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [instructions, setInstructions] = useState("");
  const [confirmDiscard, setConfirmDiscard] = useState<null | (() => void)>(null);

  const load = useCallback(async (id: number) => {
    try {
      const d = await api.draft(id);
      setDraft(d);
      setSubject(d.subject);
      setBody(d.body);
      setError(null);
    } catch (e) {
      setError(errMsg(e));
    }
  }, []);

  useEffect(() => {
    setDraft(null);
    setPreview(null);
    setTab("edit");
    setNotice(null);
    setError(null);
    setInstructions("");
    if (draftId != null) load(draftId);
  }, [draftId, load]);

  const dirty = !!draft && (subject !== draft.subject || body !== draft.body);
  const editable = !!draft && ["DRAFT", "AWAITING_REVIEW", "APPROVED"].includes(draft.status);

  const run = async (label: string, fn: () => Promise<Draft | void>, okMsg?: string) => {
    setBusy(label);
    setError(null);
    setNotice(null);
    try {
      const d = await fn();
      if (d) {
        setDraft(d);
        setSubject(d.subject);
        setBody(d.body);
      }
      if (okMsg) setNotice(okMsg);
      onChanged();
      return true;
    } catch (e) {
      setError(errMsg(e));
      return false;
    } finally {
      setBusy(null);
    }
  };

  const save = () => run("save", () => api.updateDraft(draft!.id, { subject, body }), "Changes saved.");
  const patchField = (p: DraftPatch, msg: string) => run("patch", () => api.updateDraft(draft!.id, p), msg);

  // Actions that replace the text ask first when there are unsaved edits.
  const guard = (fn: () => void) => (dirty ? setConfirmDiscard(() => fn) : fn());

  const regenerate = (alternative: boolean) =>
    guard(() =>
      run(
        alternative ? "alt" : "regen",
        () => api.regenerateDraft(draft!.id, alternative, instructions),
        alternative ? "Alternative version generated." : "Draft regenerated.",
      ),
    );

  const approve = async () => {
    if (dirty && !(await run("save", () => api.updateDraft(draft!.id, { subject, body })))) return;
    await run("approve", () => api.approveDraft(draft!.id), "Approved. It will be sent when you send approved drafts.");
  };

  const sendNow = async () => {
    if (dirty && !(await run("save", () => api.updateDraft(draft!.id, { subject, body })))) return;
    let d = draft!;
    if (d.status !== "APPROVED") {
      setBusy("approve");
      try {
        d = await api.approveDraft(d.id);
        setDraft(d);
        onChanged();
      } catch (e) {
        setError(errMsg(e));
        setBusy(null);
        return;
      }
      setBusy(null);
    }
    onSendNow(d);
  };

  const openPreview = async () => {
    setTab("preview");
    if (dirty) {
      setPreview(null);
      return;
    }
    try {
      setPreview(await api.previewDraft(draft!.id));
    } catch (e) {
      setError(errMsg(e));
    }
  };

  const ctx = draft?.context || {};
  const history = ctx.contact_history;
  const account = accounts.find((a) => a.id === draft?.sender_account_id);

  return (
    <Modal
      open={draftId != null}
      size="xl"
      title={draft ? `Review email to ${draft.business_name}` : "Review email"}
      onClose={onClose}
      footer={
        draft && (
          <div className="flex w-full flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap gap-2">
              {editable && (
                <Button variant="ghost" onClick={() => run("cancel", () => api.cancelDraft(draft.id), "Draft cancelled; it will not be sent.")} loading={busy === "cancel"}>
                  Cancel this email
                </Button>
              )}
              {(draft.status === "FAILED" || draft.status === "CANCELLED") && (
                <Button variant="secondary" onClick={() => run("reopen", () => api.reopenDraft(draft.id), "Reopened for review.")} loading={busy === "reopen"}>
                  Reopen for review
                </Button>
              )}
            </div>
            <div className="flex flex-wrap gap-2">
              <Button variant="secondary" onClick={onClose}>
                Close
              </Button>
              {editable && (
                <Button variant="secondary" onClick={save} disabled={!dirty} loading={busy === "save"}>
                  Save changes
                </Button>
              )}
              {editable && draft.status !== "APPROVED" && (
                <Button variant="success" onClick={approve} loading={busy === "approve"} data-testid="approve-draft">
                  Approve
                </Button>
              )}
              {editable && (
                <Button variant="danger" onClick={sendNow} loading={busy === "approve"}>
                  Send now…
                </Button>
              )}
            </div>
          </div>
        )
      }
    >
      {!draft && !error && <p className="text-slate-500">Loading…</p>}
      {error && (
        <div className="mb-3">
          <Alert tone="error" onClose={() => setError(null)}>
            {error}
          </Alert>
        </div>
      )}
      {draft && (
        <div className="grid gap-5 lg:grid-cols-[320px_1fr]">
          {/* ---------- Who / why ---------- */}
          <aside className="space-y-4 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <Badge value={draft.status} />
              <span className="text-xs text-slate-500">
                Version {draft.variant} · {draft.source === "ai" ? "AI written" : "Proposal/template text"}
                {draft.edited ? " · edited by you" : ""}
              </span>
            </div>

            <section className="space-y-1">
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">To</p>
              <p className="font-medium text-slate-900">{ctx.contact_name || draft.recipient_name}</p>
              <p className="break-all text-slate-700">{draft.recipient_email}</p>
              {ctx.job_title && <p className="text-slate-500">{ctx.job_title}</p>}
              <div className="pt-1">
                <ContactBadge state={history?.state} />
                {history?.state === "previously_contacted" && (
                  <p className="mt-1 text-xs text-amber-700">
                    Emailed {history.sent_count}× before, last on {formatDate(history.last_sent_at)}.
                  </p>
                )}
              </div>
              {history?.state === "previously_contacted" && editable && (
                <label className="mt-2 flex items-center gap-2 text-xs text-slate-700">
                  <input
                    type="checkbox"
                    checked={!!draft.allow_repeat}
                    onChange={(e) => patchField({ allow_repeat: e.target.checked }, "Saved.")}
                  />
                  Allow follow-up to this address
                </label>
              )}
            </section>

            <section className="space-y-1">
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Company</p>
              <p className="font-medium text-slate-900">{draft.business_name}</p>
              {draft.website && (
                <a href={websiteHref(draft.website)} target="_blank" rel="noreferrer" className="break-all text-brand-700 hover:underline">
                  {draft.website.replace(/^https?:\/\//, "").replace(/\/$/, "")}
                </a>
              )}
              <p className="text-slate-500">{[ctx.industry, [ctx.city, ctx.state].filter(Boolean).join(", ")].filter(Boolean).join(" · ")}</p>
              <div className="flex flex-wrap items-center gap-2 pt-1">
                <FitBadge fit={ctx.prospect_fit} />
                {ctx.lead_score != null && <span className="text-xs text-slate-500">Lead score {ctx.lead_score}</span>}
              </div>
              {ctx.fit_reason && <p className="text-xs text-slate-500">{ctx.fit_reason}</p>}
            </section>

            <Field
              label="Recipient type"
              htmlFor="d-rtype"
              hint={
                ctx.recipient_type_source
                  ? `${SOURCE_LABELS[ctx.recipient_type_source] || ctx.recipient_type_source}${ctx.recipient_type_evidence ? ` — ${ctx.recipient_type_evidence}` : ""}`
                  : undefined
              }
            >
              <select
                id="d-rtype"
                className={inputCls}
                value={draft.recipient_type}
                disabled={!editable}
                onChange={(e) =>
                  patchField({ recipient_type: e.target.value as Draft["recipient_type"] }, "Recipient type saved. Click Regenerate to adapt the wording.")
                }
              >
                {recipientTypes.map((t) => (
                  <option key={t.key} value={t.key}>
                    {t.label}
                  </option>
                ))}
              </select>
            </Field>

            <Field label="Service / proposal" htmlFor="d-proposal" hint="The proposal library itself is never changed.">
              <select
                id="d-proposal"
                className={inputCls}
                value={draft.proposal_id || ""}
                disabled={!editable}
                onChange={(e) => patchField({ proposal_id: e.target.value }, "Proposal saved. Click Regenerate to use it in the text.")}
              >
                <option value="">No specific proposal</option>
                {proposals.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.id}. {p.category}
                  </option>
                ))}
              </select>
            </Field>
            {!!ctx.proposal_lines?.length && (
              <details className="text-xs text-slate-600">
                <summary className="cursor-pointer font-medium text-slate-700">Proposal points used</summary>
                <ul className="mt-1 list-disc space-y-1 pl-4">
                  {ctx.proposal_lines.map((l, i) => (
                    <li key={i}>{l}</li>
                  ))}
                </ul>
              </details>
            )}

            <Field
              label="Send from"
              htmlFor="d-account"
              hint={
                account
                  ? account.blocked_reason || `${account.remaining_today} of ${account.effective_daily_limit} left today`
                  : "Choose which account sends this email."
              }
            >
              <select
                id="d-account"
                className={inputCls}
                value={draft.sender_account_id ?? ""}
                disabled={!editable}
                onChange={(e) => patchField({ sender_account_id: e.target.value ? Number(e.target.value) : null }, "Sending account saved.")}
              >
                <option value="">— choose —</option>
                {accounts.map((a) => (
                  <option key={a.id} value={a.id} disabled={!a.is_active}>
                    {accountLabel(a)}
                    {!a.is_active ? " (off)" : ""}
                  </option>
                ))}
              </select>
            </Field>

            {ctx.ai_notes && Object.keys(ctx.ai_notes).length > 0 && (
              <details className="text-xs text-slate-600">
                <summary className="cursor-pointer font-medium text-slate-700">AI qualification notes</summary>
                <dl className="mt-1 space-y-1">
                  {Object.entries(ctx.ai_notes).map(([k, v]) => (
                    <div key={k}>
                      <dt className="font-medium">{k.replace(/_/g, " ")}</dt>
                      <dd>{String(v)}</dd>
                    </div>
                  ))}
                </dl>
              </details>
            )}
          </aside>

          {/* ---------- The email ---------- */}
          <div className="min-w-0 space-y-3">
            {!!draft.problems?.length && (
              <Alert tone="error" title="Can't be approved yet">
                <ul className="list-disc pl-4">
                  {draft.problems.map((p) => (
                    <li key={p}>{p}</li>
                  ))}
                </ul>
              </Alert>
            )}
            {!!draft.warnings?.length && (
              <Alert tone="warning" title="Check before sending">
                <ul className="list-disc pl-4">
                  {draft.warnings.map((p) => (
                    <li key={p}>{p}</li>
                  ))}
                </ul>
              </Alert>
            )}
            {draft.error && draft.status !== "SENT" && <Alert tone={draft.status === "FAILED" ? "error" : "warning"}>{draft.error}</Alert>}
            {notice && (
              <Alert tone="success" onClose={() => setNotice(null)}>
                {notice}
              </Alert>
            )}
            {confirmDiscard && (
              <Alert tone="warning" title="Discard your unsaved edits?">
                <div className="mt-2 flex gap-2">
                  <Button
                    variant="danger"
                    onClick={() => {
                      const fn = confirmDiscard;
                      setConfirmDiscard(null);
                      fn();
                    }}
                  >
                    Discard and continue
                  </Button>
                  <Button variant="secondary" onClick={() => setConfirmDiscard(null)}>
                    Keep editing
                  </Button>
                </div>
              </Alert>
            )}

            <div className="flex gap-1 border-b border-slate-200" role="tablist">
              {(
                [
                  ["edit", "Edit"],
                  ["preview", "Preview final email"],
                  ["original", "Generated version"],
                ] as [Tab, string][]
              ).map(([k, label]) => (
                <button
                  key={k}
                  role="tab"
                  aria-selected={tab === k}
                  onClick={() => (k === "preview" ? openPreview() : setTab(k))}
                  className={cx(
                    "-mb-px border-b-2 px-3 py-2 text-sm font-medium",
                    tab === k ? "border-brand-600 text-brand-700" : "border-transparent text-slate-500 hover:text-slate-700",
                  )}
                >
                  {label}
                </button>
              ))}
            </div>

            {tab === "edit" && (
              <div className="space-y-3">
                <Field label="Subject" htmlFor="d-subject">
                  <input id="d-subject" className={inputCls} value={subject} maxLength={300} disabled={!editable} onChange={(e) => setSubject(e.target.value)} />
                </Field>
                <Field label="Email body" htmlFor="d-body" hint="The signature is included; the opt-out footer is added when sending (see Preview).">
                  <textarea
                    id="d-body"
                    rows={16}
                    className={cx(inputCls, "font-sans leading-relaxed")}
                    value={body}
                    disabled={!editable}
                    onChange={(e) => setBody(e.target.value)}
                  />
                </Field>
                {dirty && <p className="text-xs text-amber-700">Unsaved changes.</p>}

                {editable && (
                  <div className="space-y-2 rounded-lg bg-slate-50 p-3">
                    <Field label="Instructions for the AI (optional)" htmlFor="d-instr" hint='e.g. "Shorter", "Mention permit drawings", "More formal".'>
                      <input id="d-instr" className={inputCls} value={instructions} maxLength={1000} onChange={(e) => setInstructions(e.target.value)} />
                    </Field>
                    <div className="flex flex-wrap gap-2">
                      <Button variant="secondary" onClick={() => regenerate(false)} loading={busy === "regen"} disabled={!!busy}>
                        ↻ Regenerate
                      </Button>
                      <Button variant="secondary" onClick={() => regenerate(true)} loading={busy === "alt"} disabled={!!busy}>
                        ⇄ Alternative version
                      </Button>
                      {(draft.edited === 1 || dirty) && (
                        <Button
                          variant="ghost"
                          onClick={() => guard(() => run("revert", () => api.revertDraft(draft.id), "Back to the generated version."))}
                          disabled={!!busy}
                        >
                          Undo my edits
                        </Button>
                      )}
                    </div>
                  </div>
                )}
              </div>
            )}

            {tab === "preview" &&
              (dirty ? (
                <Alert tone="info">Save your changes to preview the final email.</Alert>
              ) : !preview ? (
                <p className="text-slate-500">Loading preview…</p>
              ) : (
                <div className="rounded-lg border border-slate-200">
                  <dl className="grid grid-cols-[80px_1fr] gap-y-1 border-b border-slate-100 bg-slate-50 px-4 py-3 text-xs">
                    <dt className="text-slate-500">From</dt>
                    <dd className="break-all">{preview.from}</dd>
                    <dt className="text-slate-500">To</dt>
                    <dd className="break-all">{preview.to}</dd>
                    <dt className="text-slate-500">Subject</dt>
                    <dd className="font-medium">{preview.subject}</dd>
                  </dl>
                  <pre className="max-h-[50vh] overflow-auto whitespace-pre-wrap px-4 py-3 font-sans text-sm">{preview.body}</pre>
                </div>
              ))}

            {tab === "original" && (
              <div className="rounded-lg border border-slate-200">
                <p className="border-b border-slate-100 bg-slate-50 px-4 py-2 text-xs text-slate-500">
                  As generated (version {draft.variant}). Your edits never change this or the proposal library.
                </p>
                <p className="px-4 pt-3 text-sm font-medium">{draft.generated_subject}</p>
                <pre className="max-h-[50vh] overflow-auto whitespace-pre-wrap px-4 py-3 font-sans text-sm">{draft.generated_body}</pre>
              </div>
            )}

            {draft.status === "SENT" && (
              <p className="text-xs text-slate-500">
                Sent {formatDate(draft.sent_at)} · campaign {draft.campaign_id} · Message-ID {draft.message_id}
              </p>
            )}
          </div>
        </div>
      )}
    </Modal>
  );
}
