"use client";

import { useEffect, useRef, useState, type PointerEvent } from "react";
import type { Fact, ParcelPoint } from "./types";

type Lot = { id: string; point: ParcelPoint; fields: Fact[] };
const WIDTH = 512;
const HEIGHT = 320;
const TILE = 256;
const IMAGERY = "https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile";

export function earthUrl(point: Pick<ParcelPoint, "lat" | "lon">) {
  return `https://earth.google.com/web/@${point.lat},${point.lon},120a,350d,35y,0h,45t,0r`;
}

function world(point: Pick<ParcelPoint, "lat" | "lon">, zoom: number) {
  const scale = TILE * 2 ** zoom;
  const latitude = point.lat * Math.PI / 180;
  return { x: (point.lon + 180) / 360 * scale, y: (1 - Math.asinh(Math.tan(latitude)) / Math.PI) / 2 * scale };
}

export function ParcelMap({ lots, inspect, autoImagery = false }: {
  lots: Lot[];
  inspect: (fact: Fact, control: HTMLElement | SVGElement) => void;
  autoImagery?: boolean;
}) {
  const [selectedId, select] = useState(lots[0]?.id);
  const [zoom, setZoom] = useState(17);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [imagery, setImagery] = useState(autoImagery);
  const [size, setSize] = useState({ width: 0, height: 0 });
  const viewport = useRef<HTMLDivElement>(null);
  const drag = useRef<{ x: number; y: number; from: typeof pan }>(null);
  const selected = lots.find(lot => lot.id === selectedId) || lots[0];
  const hasParcels = lots.length > 0;
  useEffect(() => {
    const element = viewport.current;
    if (!hasParcels || !element) return;
    const observer = new ResizeObserver(([entry]) => setSize({
      width: entry.contentRect.width, height: entry.contentRect.height,
    }));
    observer.observe(element);
    return () => observer.disconnect();
  }, [hasParcels]);
  if (!selected) return <section className="parcel-map" aria-label="Satellite and Google Earth parcel explorer">
    <h4>Satellite &amp; Google Earth 3D Parcel Explorer</h4>
    <p className="candidate-note">The publisher supplied no parcel geometry for this view.</p>
  </section>;
  const focus = world(selected.point, zoom);
  const west = focus.x - WIDTH / 2 + pan.x;
  const north = focus.y - HEIGHT / 2 + pan.y;
  const column = Math.floor(west / TILE);
  const row = Math.floor(north / TILE);
  const columns = Math.ceil((west + WIDTH) / TILE) - column;
  const rows = Math.ceil((north + HEIGHT) / TILE) - row;
  const markers: { lot: Lot; x: number; y: number }[] = [];
  for (const lot of [selected, ...lots.filter(item => item.id !== selected.id)]) {
    const position = world(lot.point, zoom);
    const x = (position.x - west) / WIDTH * size.width;
    const y = (position.y - north) / HEIGHT * size.height;
    if (x >= 16 && x <= size.width - 16 && y >= 16 && y <= size.height - 16 &&
        markers.every(marker => Math.abs(marker.x - x) >= 40 || Math.abs(marker.y - y) >= 40)) {
      markers.push({ lot, x, y });
    }
  }
  const move = (x: number, y: number) => setPan(previous => ({ x: previous.x + x, y: previous.y + y }));
  const choose = (lot: Lot) => { select(lot.id); setPan({ x: 0, y: 0 }); };
  function startDrag(event: PointerEvent<HTMLDivElement>) {
    if ((event.target as Element).closest("button") || event.button !== 0) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    drag.current = { x: event.clientX, y: event.clientY, from: pan };
  }

  return <section className="parcel-map" aria-label="Satellite and Google Earth parcel explorer">
    <h4>Satellite &amp; Google Earth 3D Parcel Explorer</h4>
    <div className="evidence-actions">
      <button type="button" className="button secondary" onClick={() => setImagery(value => !value)} aria-pressed={imagery}>
        {imagery ? "Hide satellite imagery" : "Load satellite imagery"}</button>
      <button type="button" className="button subtle" aria-label="Zoom in" disabled={zoom >= 20} onClick={() => setZoom(value => value + 1)}>+</button>
      <button type="button" className="button subtle" aria-label="Zoom out" disabled={zoom <= 12} onClick={() => setZoom(value => value - 1)}>−</button>
      <button type="button" className="button subtle" aria-label="Pan west" onClick={() => move(-90, 0)}>←</button>
      <button type="button" className="button subtle" aria-label="Pan north" onClick={() => move(0, -90)}>↑</button>
      <button type="button" className="button subtle" aria-label="Pan south" onClick={() => move(0, 90)}>↓</button>
      <button type="button" className="button subtle" aria-label="Pan east" onClick={() => move(90, 0)}>→</button>
    </div>
    <div className="parcel-map-viewport" ref={viewport} onPointerDown={startDrag} onPointerUp={() => { drag.current = null; }}
      onLostPointerCapture={() => { drag.current = null; }}
      onPointerCancel={() => { drag.current = null; }} onPointerMove={event => {
        const start = drag.current;
        if (!start) return;
        const scale = WIDTH / event.currentTarget.clientWidth;
        setPan({ x: start.from.x - (event.clientX - start.x) * scale, y: start.from.y - (event.clientY - start.y) * scale });
      }}>
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} aria-hidden="true" className="parcel-map-grid">
        <path d="M0 80H512 M0 160H512 M0 240H512 M128 0V320 M256 0V320 M384 0V320" />
      </svg>
      {imagery && Array.from({ length: columns * rows }, (_, index) => {
        const x = column + index % columns;
        const y = row + Math.floor(index / columns);
        if (x < 0 || y < 0 || x >= 2 ** zoom || y >= 2 ** zoom) return null;
        return <div aria-hidden="true" key={`${zoom}/${y}/${x}`} className="parcel-map-tile"
          style={{ left: `${(x * TILE - west) / WIDTH * 100}%`, top: `${(y * TILE - north) / HEIGHT * 100}%` }}>
          {/* The tile service owns these fixed, opt-in public imagery URLs. */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={`${IMAGERY}/${zoom}/${y}/${x}`} alt="" referrerPolicy="no-referrer" draggable={false}
            onError={event => { event.currentTarget.hidden = true; }} />
        </div>;
      })}
      {markers.map(({ lot, x, y }) => <button key={lot.id} type="button" className="parcel-marker"
          aria-label={`Map marker for parcel ${lot.id}`} aria-pressed={lot.id === selected.id}
          style={{ left: x, top: y }} onClick={() => choose(lot)}>{lots.indexOf(lot) + 1}</button>)}
    </div>
    {imagery && <p className="candidate-note">Imagery © Esri, Maxar, Earthstar Geographics and the GIS User Community.</p>}
    <label className="field">Parcel<select value={selected.id} onChange={event => {
      const lot = lots.find(item => item.id === event.target.value);
      if (lot) choose(lot);
    }}>{lots.map(lot => <option key={lot.id}>{lot.id}</option>)}</select></label>
    {markers.length < lots.length && <p className="candidate-note">Use the parcel list to select lots outside the map or close to another marker.</p>}
    <div className="roll-signal">
      <strong>{selected.id} · {selected.point.evidence.source.provider}</strong>
      {selected.fields.filter(fact => ["Situs street name", "Subdivision / plat", "Owner on tax roll", "Deed year"].includes(fact.label))
        .map((fact, index) => <button className="briefing-claim" key={index} type="button"
          onClick={event => inspect(fact, event.currentTarget)}>{fact.label} · {String(fact.value)}</button>)}
      <div className="evidence-actions">
        <button type="button" className="button secondary" onClick={event => inspect(selected.point.evidence, event.currentTarget)}>Map provenance</button>
        <a href={selected.point.evidence.source.url} target="_blank" rel="noopener noreferrer">Official tax-roll record</a>
        <a href={earthUrl(selected.point)} target="_blank" rel="noopener noreferrer">Open in Google Earth 3D</a>
      </div>
    </div>
  </section>;
}
