"use client";

import { useEffect, useMemo } from "react";
import { CircleMarker, MapContainer, TileLayer, Tooltip, useMap } from "react-leaflet";
import L from "leaflet";
import type { Lead } from "@/lib/types";
import "leaflet/dist/leaflet.css";

type Item = { lead: Lead; point: [number, number] | null; key: string | number };
type Props = { items: Item[]; selectedKey: string | number | null; onSelect: (key: string | number) => void; searchLocation: string; onSeeResults?: () => void };

function markerColor(status: string | null | undefined) {
  const value = String(status || "NEW").toUpperCase();
  if (value === "QUALIFIED") return "#be123c";
  if (value === "REJECTED") return "#94a3b8";
  if (value === "REVIEW") return "#fbbf24";
  if (value === "IN_PROGRESS") return "#38bdf8";
  return "#64748b";
}

function Recenter({ points, resetKey }: { points: [number, number][]; resetKey: string }) {
  const map = useMap();
  const fitPoints = useMemo(() => points, [points]);
  useEffect(() => {
    if (!fitPoints.length) return;
    if (fitPoints.length === 1) map.setView(fitPoints[0], 13, { animate: true });
    else map.fitBounds(L.latLngBounds(fitPoints), { padding: [40, 40], maxZoom: 13, animate: true });
  }, [fitPoints, map, resetKey]);
  return null;
}

function MapControls({ points, onSeeResults }: { points: [number, number][]; onSeeResults: () => void }) {
  const map = useMap();
  const reset = () => {
    if (!points.length) return;
    if (points.length === 1) map.flyTo(points[0], 13, { duration: 0.6 });
    else map.flyToBounds(L.latLngBounds(points), { padding: [40, 40], maxZoom: 13, duration: 0.6 });
  };
  return <>
    <div className="cuibex-map-controls" role="group" aria-label="Map controls">
      <button type="button" onClick={() => map.zoomIn()} aria-label="Zoom in" title="Zoom in">+</button>
      <button type="button" onClick={() => map.zoomOut()} aria-label="Zoom out" title="Zoom out">−</button>
      <span className="cuibex-map-control-divider" />
      <button type="button" className="cuibex-fit-map" onClick={reset} disabled={!points.length} aria-label="Fit map to search results" title="Fit map to search results">⌖ <span>Fit</span></button>
    </div>
    <button type="button" className="cuibex-see-results" onClick={onSeeResults}>See results <span aria-hidden="true">↓</span></button>
  </>;
}

function FocusSelected({ item }: { item: Item | null }) {
  const map = useMap();
  useEffect(() => {
    if (item?.point) map.flyTo(item.point, Math.max(map.getZoom(), 14), { duration: 0.55 });
  }, [item, map]);
  return null;
}

export default function BusinessDiscoveryMapCanvas({ items, selectedKey, onSelect, searchLocation, onSeeResults = () => undefined }: Props) {
  const points = useMemo(() => items.flatMap((item) => item.point ? [item.point] : []), [items]);
  const center: [number, number] = points[0] || [39.5, -98.35];
  const resetKey = `${searchLocation}:${points.length}:${items.map((item) => item.key).join(",")}`;

  return (
    <>
      <MapContainer center={center} zoom={points.length ? 6 : 4} scrollWheelZoom zoomControl={false} className="cuibex-leaflet-map" aria-label="Business results map">
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          maxZoom={19}
        />
        {points.length > 0 && <Recenter points={points} resetKey={resetKey} />}
        <MapControls points={points} onSeeResults={onSeeResults} />
        <FocusSelected item={items.find((item) => item.key === selectedKey) || null} />
        {items.map(({ lead, point, key }) => point && (
          <CircleMarker key={key} center={point} radius={selectedKey === key ? 10 : 8} pathOptions={{ color: lead.lead_status === "QUALIFIED" ? "#881337" : "#ffffff", weight: lead.lead_status === "QUALIFIED" ? 3 : 2, fillColor: markerColor(lead.lead_status), fillOpacity: 0.98, className: String(lead.lead_status || "").toUpperCase() === "QUALIFIED" ? "lead-qualified-marker" : undefined }} eventHandlers={{ click: () => onSelect(key) }}>
            <Tooltip direction="top" offset={[0, -6]} opacity={0.98}>{lead.business_name || "Business"} · {lead.lead_status || "Not qualified"}</Tooltip>
          </CircleMarker>
        ))}
      </MapContainer>
      <style jsx global>{`
        .cuibex-leaflet-map { position:relative; width:100%; height:100%; min-height:360px; background:#e9eef3; }
        .cuibex-leaflet-map .leaflet-control-attribution { color:#52677f; background:rgba(255,255,255,.82); }
        .cuibex-leaflet-map .leaflet-control-attribution a { color:#234c73; }
        .cuibex-leaflet-map .leaflet-tooltip { color:#172b45; background:#fff; border:1px solid #dbe3ed; box-shadow:0 4px 14px rgba(15,35,62,.16); }
        .cuibex-leaflet-map .leaflet-tooltip-top:before { border-top-color:#fff; }
        .cuibex-map-controls { position:absolute; z-index:800; top:14px; left:14px; display:flex; flex-direction:column; overflow:hidden; border:1px solid #dbe3ed; border-radius:11px; background:rgba(255,255,255,.96); box-shadow:0 5px 16px rgba(15,35,62,.15); }
        .cuibex-map-controls button { display:flex; min-width:38px; height:38px; align-items:center; justify-content:center; gap:5px; border:0; color:#1b385a; background:transparent; font:600 20px/1 ui-sans-serif,system-ui; cursor:pointer; }
        .cuibex-map-controls button:hover:not(:disabled) { color:#0b5790; background:#f0f6fb; }
        .cuibex-map-controls button:focus-visible,.cuibex-see-results:focus-visible { outline:3px solid rgba(20,86,145,.35); outline-offset:-3px; }
        .cuibex-map-controls button:disabled { color:#9aa9b9; cursor:not-allowed; }
        .cuibex-map-controls .cuibex-fit-map { height:32px; font-size:14px; }
        .cuibex-fit-map span { font-size:11px; }
        .cuibex-map-control-divider { height:1px; margin-inline:7px; background:#e5eaf0; }
        .cuibex-see-results { position:absolute; z-index:800; top:14px; right:14px; display:flex; align-items:center; gap:9px; padding:10px 14px; border:1px solid #dbe3ed; border-radius:11px; color:#173452; background:rgba(255,255,255,.96); box-shadow:0 5px 16px rgba(15,35,62,.15); font:650 12px/1.1 ui-sans-serif,system-ui; cursor:pointer; }
        .cuibex-see-results:hover { background:#f0f6fb; }
      `}</style>
    </>
  );
}
