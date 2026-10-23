"use client";

import { useEffect, useMemo, useState } from "react";
import { Alert, Button, Card, Field, inputCls, PageHeader, ProgressBar } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import type { ExtractorJob, ExtractorHistoryItem } from "@/lib/types";

const errorText = (e: unknown) => e instanceof ApiError ? e.message : String(e);
const DEMO_DIRECTORY_URL = "https://directory.cuibex.test/search?q=sample";

export default function BusinessWebsiteExtractorView() {
  const [url, setUrl] = useState(DEMO_DIRECTORY_URL);
  const [job, setJob] = useState<ExtractorJob | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [handoffBusy, setHandoffBusy] = useState(false);
  const [history, setHistory] = useState<ExtractorHistoryItem[]>([]);
  const eligibleUrls = useMemo(() => job?.stats.results.filter(r => !r.is_duplicate).map(r => r.company_url) || [], [job]);

  useEffect(() => { api.extractorHistory().then(({ items }) => setHistory(items)).catch(() => undefined); }, []);
  useEffect(() => {
    if (!job || !["queued", "running"].includes(job.status)) return;
    const timer = window.setInterval(() => api.extractorJob(job.id).then(setJob).catch(e => setError(errorText(e))), 1000);
    return () => window.clearInterval(timer);
  }, [job?.id, job?.status]);

  const start = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setError(""); setJob(null);
    try {
      const started = await api.startExtractor(url.trim()); setJob(started);
    } catch (err) { setError(errorText(err)); }
    finally { setBusy(false); }
  };

  const continueToOutreach = async () => {
    if (!eligibleUrls.length) return;
    setHandoffBusy(true); setError("");
    try {
      await api.markExtractorOutreach(eligibleUrls);
      window.location.assign(`/website-outreach?extractUrls=${encodeURIComponent(eligibleUrls.join("\n"))}`);
    } catch (err) { setError(errorText(err)); setHandoffBusy(false); }
  };

  const exportCsv = () => api.exportExtractorCsv(job?.run_id).catch(err => setError(errorText(err)));
  const progress = job?.progress;

  return <div className="space-y-6">
    <PageHeader title="Business Website Extractor" description="Collect public company website links from permitted business directories, then review them in Website Outreach." />
    <Alert tone="warning" title="Only the built-in directory demo is enabled">At the moment, the extractor runs against local sample pages and accepts {DEMO_DIRECTORY_URL}. Other directory URLs are rejected because no permitted live-directory adapter is enabled yet. Houzz is disabled until access is authorized.</Alert>
    {error && <Alert tone="error" title="Could not complete the request">{error}</Alert>}
    <Card title="Start an extraction" description="Run the built-in directory sample. Live directories need an enabled, permitted adapter.">
      <form className="space-y-4" onSubmit={start}>
        <Field label="Business directory search URL" htmlFor="extractor-url" hint="Use the built-in sample URL to confirm the extractor and results flow are working.">
          <input id="extractor-url" className={inputCls} type="url" required value={url} onChange={e => setUrl(e.target.value)} placeholder={DEMO_DIRECTORY_URL} />
        </Field>
        <Button type="submit" loading={busy || !!(job && ["queued", "running"].includes(job.status))}>Start Extraction</Button>
      </form>
    </Card>
    {history.length > 0 && <Card title="Saved extraction history" description="Previously found URLs and whether they were passed into Website Outreach."><div className="max-h-56 space-y-2 overflow-y-auto">{history.map(item => <div key={item.company_url} className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-2 text-sm"><a className="break-all text-brand-700 hover:underline" href={item.company_url} target="_blank" rel="noreferrer">{item.company_url}</a><span className="shrink-0 text-xs text-slate-500">{item.outreach_status.replaceAll("_", " ")}</span></div>)}</div><div className="mt-4"><Button variant="secondary" onClick={() => api.exportExtractorCsv().catch(err => setError(errorText(err)))}>Export all history to CSV</Button></div></Card>}
    {job && <>
      <Card title="Extraction progress" description={job.progress.message || "Preparing extraction"}>
        <div className="mb-4"><ProgressBar current={progress?.current || 0} total={progress?.total || 0} /></div>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
          {[["Profiles inspected", job.stats.profiles_inspected], ["Eligible URLs found", job.stats.eligible_urls_found], ["Duplicates skipped", job.stats.duplicate_urls_skipped], ["No website", job.stats.profiles_without_website], ["Failed profiles", job.stats.failed_profiles]].map(([label, value]) => <div key={label} className="rounded-lg bg-slate-50 p-3"><p className="text-xs text-slate-500">{label}</p><p className="mt-1 text-xl font-semibold text-brand-900">{value}</p></div>)}
        </div>
        <p className="mt-4 text-sm text-slate-600">Status: <span className="font-semibold capitalize">{job.status}</span>{job.error ? ` — ${job.error}` : ""}</p>
      </Card>
      <Card title="Company website URLs" description="Only eligible official website URLs are shown. No profile details are collected.">
        <div className="max-h-72 space-y-2 overflow-y-auto rounded-lg border border-slate-200 p-3">
          {eligibleUrls.length ? eligibleUrls.map(item => <a key={item} href={item} target="_blank" rel="noreferrer" className="block break-all text-sm text-brand-700 hover:underline">{item}</a>) : <p className="text-sm text-slate-500">URLs will appear here as profiles are processed.</p>}
        </div>
        <div className="mt-4 flex flex-wrap gap-2">
          <Button variant="secondary" disabled={!job.stats.results.length} onClick={exportCsv}>Export CSV</Button>
          <Button onClick={continueToOutreach} loading={handoffBusy} disabled={!eligibleUrls.length || job.status !== "succeeded"}>Continue to Website Outreach ({eligibleUrls.length})</Button>
        </div>
      </Card>
    </>}
  </div>;
}







