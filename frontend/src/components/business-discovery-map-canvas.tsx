"use client";

import { useEffect, useMemo } from "react";
import { CircleMarker, MapContainer, TileLayer, Tooltip, useMap } from "react-leaflet";
import L from "leaflet";
import type { Lead } from "@/lib/types";
import "leaflet/dist/leaflet.css";

type Item = { lead: Lead; point: [number, number] | null; key: string | number };
type Props = { items: Item[]; selectedKey: string | number | null; onSelect: (key: string | number) => void; searchLocation: string; newlyQualifiedIds?: Set<number> };

function markerColor(status: string | null | undefined) {
  const value = String(status || "NEW").toUpperCase();
  if (value === "QUALIFIED") return "#ef4444";
  if (value === "REJECTED") return "#fb7185";
  if (value === "REVIEW") return "#fbbf24";
  if (value === "IN_PROGRESS") return "#38bdf8";
  return "#a5b4fc";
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

function RecenterControl({ points }: { points: [number, number][] }) {
  const map = useMap();
  const reset = () => {
    if (!points.length) return;
    if (points.length === 1) map.flyTo(points[0], 13, { duration: 0.6 });
    else map.flyToBounds(L.latLngBounds(points), { padding: [40, 40], maxZoom: 13, duration: 0.6 });
  };
  return <button type="button" className="leaflet-control cuibex-reset-map" onClick={reset} aria-label="Fit map to search results" title="Fit map to search results">⌖ <span>Fit results</span></button>;
}

function FocusSelected({ item }: { item: Item | null }) {
  const map = useMap();
  useEffect(() => {
    if (item?.point) map.flyTo(item.point, Math.max(map.getZoom(), 14), { duration: 0.55 });
  }, [item, map]);
  return null;
}

export default function BusinessDiscoveryMapCanvas({ items, selectedKey, onSelect, searchLocation, newlyQualifiedIds = new Set() }: Props) {
  const points = useMemo(() => items.flatMap((item) => item.point ? [item.point] : []), [items]);
  const center: [number, number] = points[0] || [39.5, -98.35];
  const resetKey = `${searchLocation}:${points.length}:${items.map((item) => item.key).join(",")}`;

  return (
    <>
      <MapContainer center={center} zoom={points.length ? 6 : 4} scrollWheelZoom zoomControl className="cuibex-leaflet-map" aria-label="Business results map">
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          maxZoom={19}
        />
        {points.length > 0 && <Recenter points={points} resetKey={resetKey} />}
        <RecenterControl points={points} />
        <FocusSelected item={items.find((item) => item.key === selectedKey) || null} />
        {items.map(({ lead, point, key }) => point && (
          <CircleMarker key={key} center={point} radius={selectedKey === key ? 10 : 8} pathOptions={{ color: lead.lead_status === "QUALIFIED" ? "#ef4444" : "#0f172a", weight: lead.lead_status === "QUALIFIED" ? 3 : 2, fillColor: markerColor(lead.lead_status), fillOpacity: 0.95, className: lead.id != null && newlyQualifiedIds.has(Number(lead.id)) ? "lead-qualified-marker" : undefined }} eventHandlers={{ click: () => onSelect(key) }}>
            <Tooltip direction="top" offset={[0, -6]} opacity={0.98}>{lead.business_name || "Business"} · {lead.lead_status || "Not qualified"}</Tooltip>
          </CircleMarker>
        ))}
      </MapContainer>
      <style jsx global>{`
        .cuibex-leaflet-map { width: 100%; height: 100%; min-height: 360px; background: #0f172a; }
        .cuibex-leaflet-map .leaflet-control-zoom { border: 1px solid rgba(255,255,255,.14); overflow: hidden; border-radius: 10px; box-shadow: 0 8px 24px rgba(2,6,23,.3); }
        .cuibex-leaflet-map .leaflet-control-zoom a { width: 36px; height: 36px; line-height: 34px; color: #e2e8f0; background: #111827; border-color: rgba(255,255,255,.1); }
        .cuibex-leaflet-map .leaflet-control-zoom a:hover { color: white; background: #312e81; }
        .cuibex-leaflet-map .leaflet-control-attribution { color: #cbd5e1; background: rgba(15,23,42,.8); }
        .cuibex-leaflet-map .leaflet-control-attribution a { color: #c7d2fe; }
        .cuibex-leaflet-map .leaflet-popup-content-wrapper, .cuibex-leaflet-map .leaflet-tooltip { color: #f8fafc; background: #0f172a; border: 1px solid rgba(255,255,255,.12); }
        .cuibex-leaflet-map .leaflet-tooltip-top:before { border-top-color: #0f172a; }
        .cuibex-reset-map { display:flex; align-items:center; gap:6px; padding:8px 10px; border:1px solid rgba(255,255,255,.14); border-radius:9px; color:#e2e8f0; background:#111827; box-shadow:0 8px 24px rgba(2,6,23,.3); font:600 12px/1.2 ui-sans-serif,system-ui; cursor:pointer; }
        .cuibex-reset-map:hover { background:#312e81; color:white; }
      `}</style>
    </>
  );
}
