import { useEffect, useRef } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";

export type MapPoint = { key: string; lat: number; lon: number; color: string; radius: number; label: string; onClick?: () => void };

/** Leaflet map with circle markers (OpenStreetMap tiles). */
export function MapView({ points }: { points: MapPoint[] }) {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const layer = useRef<L.LayerGroup | null>(null);
  const fitted = useRef(false);

  useEffect(() => {
    if (!el.current || map.current) return;
    map.current = L.map(el.current, { scrollWheelZoom: false }).setView([51.0, 10.3], 6);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 18,
      attribution: "&copy; OpenStreetMap contributors",
    }).addTo(map.current);
    layer.current = L.layerGroup().addTo(map.current);
    return () => {
      map.current?.remove();
      map.current = null;
      fitted.current = false;
    };
  }, []);

  useEffect(() => {
    const g = layer.current;
    if (!g) return;
    g.clearLayers();
    for (const p of points) {
      const marker = L.circleMarker([p.lat, p.lon], {
        radius: p.radius,
        color: getComputedStyle(document.documentElement).getPropertyValue("--surface") || "#fff",
        weight: 2,
        fillColor: p.color,
        fillOpacity: 0.9,
      });
      // Labels are data: set as text, not HTML.
      const tip = document.createElement("div");
      tip.textContent = p.label;
      tip.style.whiteSpace = "pre-line";
      marker.bindTooltip(tip);
      if (p.onClick) marker.on("click", p.onClick);
      marker.addTo(g);
    }
    if (points.length && !fitted.current) {
      map.current?.fitBounds(L.latLngBounds(points.map((p) => [p.lat, p.lon])), { padding: [24, 24], animate: false });
      fitted.current = true;
    }
  }, [points]);

  return <div ref={el} className="map" />;
}
