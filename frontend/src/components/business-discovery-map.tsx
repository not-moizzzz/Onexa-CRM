"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import dynamic from "next/dynamic";
import type { Lead } from "@/lib/types";
import { Button } from "@/components/ui";

const MapCanvas = dynamic(() => import("./business-discovery-map-canvas"), {
  ssr: false,
  loading: () => <div className="flex h-[460px] items-center justify-center bg-slate-900 text-sm text-slate-300">Preparing interactive map…</div>,
});

type Props = {
  leads: Lead[];
  keyword: string;
  location: string;
  busy?: boolean;
  newlyQualifiedIds?: Set<number>;
  onSelectLead?: (lead: Lead) => void;
};

function coords(lead: Lead): [number, number] | null {
  if (lead.search_latitude == null || lead.search_longitude == null) return null;
  const lat = Number(lead.search_latitude);
  const lng = Number(lead.search_longitude);
  return Number.isFinite(lat) && Number.isFinite(lng) && lat >= -90 && lat <= 90 && lng >= -180 && lng <= 180
    ? [lat, lng]
    : null;
}

function missingReason(lead: Lead) {
  if (lead.coordinate_diagnostic === "invalid") return "Provider returned invalid coordinates";
  if (lead.coordinate_diagnostic === "missing") return "Provider did not return coordinates";
  return "No coordinates in search result";
}

function status(lead: Lead) {
  const raw = String(lead.lead_status || "NEW").toUpperCase();
  if (raw === "QUALIFIED") return { label: "Qualified", dot: "bg-emerald-400", text: "text-emerald-300" };
  if (raw === "REJECTED") return { label: "Not suitable", dot: "bg-rose-400", text: "text-rose-300" };
  if (raw === "REVIEW") return { label: "Needs review", dot: "bg-amber-400", text: "text-amber-300" };
  if (raw === "IN_PROGRESS") return { label: "In progress", dot: "bg-sky-400", text: "text-sky-300" };
  return { label: "Not qualified", dot: "bg-slate-400", text: "text-slate-300" };
}

export default function BusinessDiscoveryMap({ leads, keyword, location, busy = false, newlyQualifiedIds = new Set(), onSelectLead }: Props) {
  const [selectedId, setSelectedId] = useState<string | number | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const mapped = useMemo(() => leads.map((lead, index) => ({ lead, point: coords(lead), key: lead.id ?? `${lead.business_name}-${index}` })), [leads]);
  const selected = mapped.find((item) => item.key === selectedId) || null;
  const mappedCount = mapped.filter((item) => item.point).length;

  useEffect(() => {
    if (selectedId != null && listRef.current) {
      listRef.current.querySelector<HTMLElement>(`[data-map-result="${CSS.escape(String(selectedId))}"]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
  }, [selectedId]);

  if (!leads.length && !busy) {
    return (
      <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-card" data-testid="business-discovery-map">
        <div className="flex h-36 flex-col items-center justify-center bg-slate-900 px-6 text-center text-sm text-slate-300">
          <span className="font-semibold text-white">No businesses found</span>
          <span className="mt-1 text-xs text-slate-400">Try a broader keyword or surrounding location.</span>
        </div>
      </section>
    );
  }

  return (
    <section className="business-discovery-map-frame" data-testid="business-discovery-map">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/10 bg-slate-950 px-5 py-4 text-white">
        <div className="min-w-0">
          <p className="text-[11px] font-semibold uppercase tracking-[.18em] text-indigo-300">Business discovery</p>
          <h2 className="mt-1 truncate text-base font-semibold">{keyword || "Search results"} <span className="font-normal text-slate-400">in {location}</span></h2>
          <p className="mt-1 text-xs text-slate-400">{leads.length} results · {mappedCount} with map locations · {leads.length - mappedCount} without coordinates</p>
        </div>
        <div className="flex items-center gap-2 text-[11px] text-slate-300" aria-label="Qualification status legend">
          {[{ label: "Qualified", dot: "bg-emerald-400" }, { label: "Review", dot: "bg-amber-400" }, { label: "New", dot: "bg-slate-400" }, { label: "Rejected", dot: "bg-rose-400" }].map((item) => (
            <span key={item.label} className="hidden items-center gap-1.5 sm:inline-flex"><i className={`h-2 w-2 rounded-full ${item.dot}`} />{item.label}</span>
          ))}
        </div>
      </div>

      {busy && <div className="flex items-center gap-3 border-b border-indigo-400/20 bg-indigo-500/10 px-5 py-3 text-sm text-indigo-100" role="status"><span className="h-4 w-4 animate-spin rounded-full border-2 border-indigo-200/30 border-t-indigo-300" />Searching and qualifying businesses…</div>}

      <div className="business-discovery-map-grid">
        <div className="business-discovery-map-canvas">
          <MapCanvas items={mapped} selectedKey={selectedId} onSelect={setSelectedId} searchLocation={location} newlyQualifiedIds={newlyQualifiedIds} />
          <div className="pointer-events-none absolute bottom-3 left-3 rounded-md border border-white/10 bg-slate-950/85 px-2.5 py-1.5 text-[10px] text-slate-300 shadow-lg">© OpenStreetMap contributors</div>
          {mappedCount === 0 && leads.length > 0 && <div className="pointer-events-none absolute inset-0 flex items-center justify-center p-6"><div className="rounded-xl border border-white/10 bg-slate-950/90 px-5 py-4 text-center text-sm text-slate-200 shadow-xl">No businesses in this result set have valid coordinates.<p className="mt-1 text-xs text-slate-400">They remain available in the results list.</p></div></div>}
        </div>

        <aside ref={listRef} className="max-h-[520px] overflow-y-auto bg-slate-900/70" aria-label="Synchronized business results">
          <div className="sticky top-0 z-10 flex items-center justify-between border-b border-white/10 bg-slate-900/95 px-4 py-3 backdrop-blur">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-300">Businesses</span>
            <span className="rounded-full bg-indigo-400/10 px-2 py-0.5 text-[11px] font-medium text-indigo-200">{leads.length}</span>
          </div>
          {leads.length === 0 ? (
            <div className="p-5 text-sm text-slate-400">{busy ? "Waiting for search results…" : "No businesses found. Try a broader keyword or location."}</div>
          ) : (
            <div className="divide-y divide-white/[.06]">
              {mapped.map(({ lead, point, key }) => {
                const state = status(lead);
                const active = selectedId === key;
                const newlyQualified = lead.id != null && newlyQualifiedIds.has(Number(lead.id));
                return (
                  <button key={key} type="button" data-map-result={key} onClick={() => { setSelectedId(key); onSelectLead?.(lead); }} className={`block w-full border-l-2 px-4 py-3 text-left transition ${active ? "border-indigo-400 bg-indigo-400/10" : "border-transparent hover:bg-white/[.04]"}`}>
                    <div className="flex items-start gap-3">
                      <span className={`mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full ring-4 ring-white/5 ${state.dot}`} />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-sm font-semibold text-white">{lead.business_name || "Unnamed business"}</span>
                        <span className="mt-1 block truncate text-xs text-slate-400">{lead.address || [lead.city, lead.state].filter(Boolean).join(", ") || "Address unavailable"}</span>
                        <span className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-[10px]">
                          <span className={`${newlyQualified ? "lead-qualified-alert" : ""} ${String(lead.lead_status).toUpperCase() === "QUALIFIED" ? "business-qualified-badge" : state.text}`}>
                            {newlyQualified && <span aria-hidden="true">⚑ </span>}
                            {String(lead.lead_status).toUpperCase() === "QUALIFIED" ? "QUALIFIED" : state.label}
                          </span>
                          {lead.industry && <span className="truncate text-slate-500">· {lead.industry}</span>}
                          {!point && <span className="text-slate-500">· {missingReason(lead)}</span>}
                        </span>
                      </span>
                      {point && <span className="text-slate-500" aria-label="Mapped">⌖</span>}
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </aside>
      </div>

      {selected && (
        <div className="border-t border-white/10 bg-slate-900 px-5 py-4 text-white" data-testid="map-business-detail">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <p className="text-xs font-medium uppercase tracking-wider text-indigo-300">Selected business</p>
              <h3 className="mt-1 text-base font-semibold">{selected.lead.business_name}</h3>
              <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-300">
                <span>{selected.lead.address || "Address unavailable"}</span>
                {selected.lead.phone && <a className="hover:text-white" href={`tel:${selected.lead.phone}`}>{selected.lead.phone}</a>}
                {selected.lead.website && <a className="text-indigo-300 hover:text-indigo-200" href={/^https?:\/\//i.test(selected.lead.website) ? selected.lead.website : `https://${selected.lead.website}`} target="_blank" rel="noreferrer">Website ↗</a>}
                <span>{selected.lead.industry || "Category unavailable"}</span>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <span className={`rounded-full bg-white/5 px-2.5 py-1 text-xs ${status(selected.lead).text}`}>{status(selected.lead).label}</span>
              <Button type="button" variant="secondary" className="!border-white/10 !bg-white/5 !text-white hover:!bg-white/10" onClick={() => onSelectLead?.(selected.lead)}>Open lead details</Button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
