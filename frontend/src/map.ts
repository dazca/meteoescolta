/** Map module — Leaflet map with star target marker and logarithmic heatmap. */

import L from 'leaflet';
import 'leaflet.heat';
import type { Station, HeatmapFrame } from './api';
import { MARKER_COLORS } from './colors';

let map: L.Map;
let markerLayer: L.LayerGroup;
let heatLayer: L.Layer | null = null;
let targetMarker: L.Marker | null = null;

let vectorCanvas: HTMLCanvasElement | null = null;
let vectorCtx: CanvasRenderingContext2D | null = null;
let lastVectorPoints: HeatmapFrame['points'] | null = null;

type GridCell = { u: number; v: number } | null;
type WindField = {
  lats: number[];
  lons: number[];
  dLat: number;
  dLon: number;
  // indexed as [ilat][ilon]
  grid: GridCell[][];
};

let lastWindField: WindField | null = null;

let windOverlayOpts: { arrows: boolean; streamlines: boolean; alpha: number; width: number } = {
  arrows: true,
  streamlines: false,
  alpha: 0.9,
  width: 2,
};
let hoverMarker: L.Marker | null = null;

// Heatmap config — matches notebook gradient
const HEATMAP_GRADIENT: Record<number, string> = {
  0: '#3b82f6', 0.3: '#22c55e', 0.55: '#f59e0b', 0.8: '#dc2626', 1: '#7f1d1d',
};
const HEATMAP_MAX = 130;

function clamp01(v: number): number {
  return Math.max(0, Math.min(1, v));
}

function hexToRgb(hex: string): { r: number; g: number; b: number } {
  const h = hex.replace('#', '').trim();
  const n = parseInt(h.length === 3 ? h.split('').map(c => c + c).join('') : h, 16);
  return { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255 };
}

function lerp(a: number, b: number, t: number): number {
  return a + (b - a) * t;
}

function colorFromGradient(norm: number): string {
  const t = clamp01(norm);
  const stops = Object.keys(HEATMAP_GRADIENT)
    .map(k => Number(k))
    .sort((a, b) => a - b);

  let lo = stops[0];
  let hi = stops[stops.length - 1];
  for (let i = 0; i < stops.length - 1; i++) {
    if (t >= stops[i] && t <= stops[i + 1]) {
      lo = stops[i];
      hi = stops[i + 1];
      break;
    }
  }

  if (hi === lo) return HEATMAP_GRADIENT[lo];
  const localT = (t - lo) / (hi - lo);
  const c0 = hexToRgb(HEATMAP_GRADIENT[lo]);
  const c1 = hexToRgb(HEATMAP_GRADIENT[hi]);
  const r = Math.round(lerp(c0.r, c1.r, localT));
  const g = Math.round(lerp(c0.g, c1.g, localT));
  const b = Math.round(lerp(c0.b, c1.b, localT));
  return `rgb(${r},${g},${b})`;
}

function ensureVectorCanvas() {
  if (!map) return;
  if (vectorCanvas && vectorCtx) return;

  const pane = map.createPane('vectorPane');
  pane.style.zIndex = '700';
  pane.style.pointerEvents = 'none';

  vectorCanvas = L.DomUtil.create('canvas', '', pane) as HTMLCanvasElement;
  vectorCanvas.style.position = 'absolute';
  vectorCanvas.style.left = '0';
  vectorCanvas.style.top = '0';
  vectorCanvas.style.pointerEvents = 'none';

  vectorCtx = vectorCanvas.getContext('2d');
  resizeVectorCanvas();

  map.on('move zoom resize', redrawWindVectors);
  map.on('mousemove', onMapMouseMove);
  map.on('mouseout', () => hideHover());
}

function resizeVectorCanvas() {
  if (!map || !vectorCanvas) return;
  const size = map.getSize();
  vectorCanvas.width = size.x;
  vectorCanvas.height = size.y;
  vectorCanvas.style.width = `${size.x}px`;
  vectorCanvas.style.height = `${size.y}px`;
}

function drawArrow(ctx: CanvasRenderingContext2D, x: number, y: number, dx: number, dy: number) {
  const x2 = x + dx;
  const y2 = y + dy;

  ctx.beginPath();
  ctx.moveTo(x, y);
  ctx.lineTo(x2, y2);
  ctx.stroke();

  const angle = Math.atan2(dy, dx);
  const headLen = Math.max(5, Math.min(10, Math.hypot(dx, dy) * 0.35));
  const a1 = angle + Math.PI * 0.75;
  const a2 = angle - Math.PI * 0.75;

  ctx.beginPath();
  ctx.moveTo(x2, y2);
  ctx.lineTo(x2 + Math.cos(a1) * headLen, y2 + Math.sin(a1) * headLen);
  ctx.lineTo(x2 + Math.cos(a2) * headLen, y2 + Math.sin(a2) * headLen);
  ctx.closePath();
  ctx.fill();
}

function uniqSorted(vals: number[]): number[] {
  const set = new Set<number>();
  for (const v of vals) set.add(v);
  return Array.from(set).sort((a, b) => a - b);
}

function buildWindField(points: HeatmapFrame['points'], speedKey: string): WindField | null {
  const latsRaw: number[] = [];
  const lonsRaw: number[] = [];
  for (const p of points) {
    const rec = p as unknown as Record<string, number>;
    if (rec.lat != null && rec.lon != null) {
      latsRaw.push(rec.lat);
      lonsRaw.push(rec.lon);
    }
  }
  const lats = uniqSorted(latsRaw);
  const lons = uniqSorted(lonsRaw);
  if (lats.length < 2 || lons.length < 2) return null;

  const dLat = lats[1] - lats[0];
  const dLon = lons[1] - lons[0];
  if (dLat === 0 || dLon === 0) return null;

  const latIndex = new Map<number, number>();
  const lonIndex = new Map<number, number>();
  lats.forEach((v, i) => latIndex.set(v, i));
  lons.forEach((v, i) => lonIndex.set(v, i));

  const grid: GridCell[][] = Array.from({ length: lats.length }, () =>
    Array.from({ length: lons.length }, () => null)
  );

  for (const p of points) {
    const rec = p as unknown as Record<string, number>;
    const lat = rec.lat;
    const lon = rec.lon;
    const speed = rec[speedKey];
    const dirFrom = rec.dir;
    if (lat == null || lon == null || speed == null || dirFrom == null) continue;

    const i = latIndex.get(lat);
    const j = lonIndex.get(lon);
    if (i == null || j == null) continue;

    // Convert meteo direction (from) to flow direction (to)
    const dirTo = (dirFrom + 180) % 360;
    const theta = dirTo * (Math.PI / 180);

    // East/North components in km/h (bearing: 0=N, 90=E)
    const u = speed * Math.sin(theta); // east
    const v = speed * Math.cos(theta); // north
    grid[i][j] = { u, v };
  }

  return { lats, lons, dLat, dLon, grid };
}

function interpolateWind(field: WindField, lat: number, lon: number): { u: number; v: number; speed: number } | null {
  const { lats, lons, dLat, dLon, grid } = field;

  const lat0 = lats[0];
  const lon0 = lons[0];
  const x = (lon - lon0) / dLon;
  const y = (lat - lat0) / dLat;

  const j0 = Math.floor(x);
  const i0 = Math.floor(y);
  const j1 = j0 + 1;
  const i1 = i0 + 1;

  if (i0 < 0 || j0 < 0 || i1 >= lats.length || j1 >= lons.length) return null;

  const fx = x - j0;
  const fy = y - i0;

  const c00 = grid[i0][j0];
  const c10 = grid[i0][j1];
  const c01 = grid[i1][j0];
  const c11 = grid[i1][j1];

  const present = [c00, c10, c01, c11].filter(Boolean) as { u: number; v: number }[];
  if (present.length === 0) return null;

  // Bilinear if all corners exist, otherwise nearest available corner.
  if (c00 && c10 && c01 && c11) {
    const u0 = lerp(c00.u, c10.u, fx);
    const u1 = lerp(c01.u, c11.u, fx);
    const v0 = lerp(c00.v, c10.v, fx);
    const v1 = lerp(c01.v, c11.v, fx);
    const u = lerp(u0, u1, fy);
    const v = lerp(v0, v1, fy);
    return { u, v, speed: Math.hypot(u, v) };
  }

  // Nearest corner fallback
  const candidates: Array<{ cell: { u: number; v: number }; dx: number; dy: number }> = [];
  if (c00) candidates.push({ cell: c00, dx: fx, dy: fy });
  if (c10) candidates.push({ cell: c10, dx: 1 - fx, dy: fy });
  if (c01) candidates.push({ cell: c01, dx: fx, dy: 1 - fy });
  if (c11) candidates.push({ cell: c11, dx: 1 - fx, dy: 1 - fy });
  candidates.sort((a, b) => (a.dx * a.dx + a.dy * a.dy) - (b.dx * b.dx + b.dy * b.dy));
  const best = candidates[0]?.cell;
  if (!best) return null;
  return { u: best.u, v: best.v, speed: Math.hypot(best.u, best.v) };
}

function redrawWindVectors() {
  if (!map || !vectorCanvas || !vectorCtx) return;
  resizeVectorCanvas();
  vectorCtx.clearRect(0, 0, vectorCanvas.width, vectorCanvas.height);

  if (!lastVectorPoints || !lastWindField) return;

  const ctx = vectorCtx;
  const zoom = map.getZoom();
  const zoomScale = 0.95 + (zoom - 11) * 0.08;
  const samplePx = Math.max(26, Math.round(52 - zoom * 2.2)); // denser when zoomed in

  const vecAlpha = clamp01(windOverlayOpts.alpha);
  const vecWidth = Math.max(1, Math.min(8, windOverlayOpts.width));

  // Streamlines (draw first, under arrows)
  if (windOverlayOpts.streamlines) {
    ctx.lineWidth = 1.5;
    ctx.globalAlpha = Math.min(0.85, vecAlpha);
    for (let sy = samplePx; sy < vectorCanvas.height; sy += samplePx) {
      for (let sx = samplePx; sx < vectorCanvas.width; sx += samplePx) {
        drawStreamline(ctx, sx, sy, zoomScale);
      }
    }
    ctx.globalAlpha = 1.0;
  }

  if (!windOverlayOpts.arrows) return;

  for (let y = Math.floor(samplePx / 2); y < vectorCanvas.height; y += samplePx) {
    for (let x = Math.floor(samplePx / 2); x < vectorCanvas.width; x += samplePx) {
      const ll = map.containerPointToLatLng([x, y]);
      const interp = interpolateWind(lastWindField, ll.lat, ll.lng);
      if (!interp) continue;

      const speed = interp.speed;
      const norm = clamp01(speed / HEATMAP_MAX);
      // Use mild gamma for better visibility without distorting color mapping
      const intensity = Math.pow(norm, 0.7);
      if (intensity < 0.03) continue;

      // Convert u/v (east/north) to bearing (0=N,90=E)
      const bearing = (Math.atan2(interp.u, interp.v) * (180 / Math.PI) + 360) % 360;
      const theta = (bearing - 90) * (Math.PI / 180);

      const color = colorFromGradient(intensity);
      const baseLen = 8;
      const len = (baseLen + intensity * 30) * zoomScale;
      const dx = Math.cos(theta) * len;
      const dy = Math.sin(theta) * len;

      // Outline (reduced alpha so it doesn't overpower the heatmap)
      ctx.globalAlpha = vecAlpha;
      ctx.lineWidth = vecWidth + 1;
      ctx.strokeStyle = 'rgba(0,0,0,0.35)';
      ctx.fillStyle = 'rgba(0,0,0,0.35)';
      drawArrow(ctx, x, y, dx, dy);

      ctx.lineWidth = vecWidth;
      ctx.strokeStyle = color;
      ctx.fillStyle = color;
      drawArrow(ctx, x, y, dx, dy);
    }
  }

  ctx.globalAlpha = 1.0;
}

function drawStreamline(ctx: CanvasRenderingContext2D, sx: number, sy: number, zoomScale: number) {
  if (!map || !vectorCanvas || !lastWindField) return;

  const maxSteps = 18;
  const stepPx = 10 * zoomScale;

  let x = sx;
  let y = sy;

  ctx.beginPath();
  ctx.moveTo(x, y);

  for (let i = 0; i < maxSteps; i++) {
    const ll = map.containerPointToLatLng([x, y]);
    const interp = interpolateWind(lastWindField, ll.lat, ll.lng);
    if (!interp) break;

    const speed = interp.speed;
    const norm = clamp01(speed / HEATMAP_MAX);
    // Use mild gamma for better visibility without distorting color mapping
    const intensity = Math.pow(norm, 0.7);
    if (intensity < 0.03) break;

    const bearing = (Math.atan2(interp.u, interp.v) * (180 / Math.PI) + 360) % 360;
    const theta = (bearing - 90) * (Math.PI / 180);
    const dx = Math.cos(theta) * stepPx;
    const dy = Math.sin(theta) * stepPx;

    x += dx;
    y += dy;
    if (x < 0 || y < 0 || x > vectorCanvas.width || y > vectorCanvas.height) break;

    ctx.strokeStyle = colorFromGradient(intensity);
    ctx.lineTo(x, y);
  }

  ctx.stroke();
}

function ensureHoverMarker() {
  if (!map) return;
  if (hoverMarker) return;
  const icon = L.divIcon({ html: '<div class="hover-label"></div>', className: '', iconSize: [10, 10], iconAnchor: [5, 22] });
  hoverMarker = L.marker([0, 0], { icon, interactive: false, zIndexOffset: 1500 }).addTo(map);
  // Start hidden
  (hoverMarker.getElement() as HTMLElement | null)?.classList.add('hidden');
}

function hideHover() {
  if (!hoverMarker) return;
  const el = hoverMarker.getElement() as HTMLElement | null;
  if (el) el.classList.add('hidden');
}

function onMapMouseMove(e: L.LeafletMouseEvent) {
  if (!map || !lastWindField) return;
  ensureHoverMarker();
  if (!hoverMarker) return;

  const ll = e.latlng;
  const interp = interpolateWind(lastWindField, ll.lat, ll.lng);
  if (!interp) {
    hideHover();
    return;
  }

  const speed = interp.speed;
  const el = hoverMarker.getElement() as HTMLElement | null;
  if (el) {
    el.classList.remove('hidden');
    const label = el.querySelector('.hover-label') as HTMLDivElement | null;
    if (label) label.textContent = `${speed.toFixed(0)} km/h`;
  }
  hoverMarker.setLatLng(ll);
}

export function initMap(containerId: string): L.Map {
  map = L.map(containerId).setView([41.4677, 2.0424], 11);
  L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
    attribution: '&copy; OSM contributors',
    maxZoom: 17,
  }).addTo(map);

  // Ensure the heatmap is drawn above station overlays.
  const heatPane = map.createPane('heatmapPane');
  heatPane.style.zIndex = '650';
  heatPane.style.pointerEvents = 'none';

  // Vectors pane (canvas) will be created on-demand.

  markerLayer = L.layerGroup().addTo(map);

  return map;
}

export function setTarget(lat: number, lon: number) {
  if (targetMarker) targetMarker.remove();
  const starIcon = L.divIcon({
    html: '<div style="font-size:28px;color:#d93025;text-shadow:0 0 4px #fff,0 0 2px #fff;line-height:1">★</div>',
    className: '',
    iconSize: [28, 28],
    iconAnchor: [14, 14],
  });
  targetMarker = L.marker([lat, lon], { icon: starIcon, zIndexOffset: 1000 }).addTo(map);
  targetMarker.bindPopup(`<b>★ Target</b><br>${lat.toFixed(4)}N, ${lon.toFixed(4)}E`);
  map.setView([lat, lon], 11);
}

export function plotStations(stations: Station[]) {
  markerLayer.clearLayers();
  for (const s of stations) {
    const color = MARKER_COLORS[s.type] || '#34495e';
    const r = s.type === 'XEMA' ? 7 : 6;
    const marker = L.circleMarker([s.lat, s.lon], {
      radius: r, color, fillColor: color,
      fillOpacity: s.has_data ? 0.9 : 0.4, weight: 1.5,
    });
    let popup = `<b>${s.name}</b><br>${s.type} | ${s.dist_km.toFixed(1)} km`;
    if (s.elev_m != null) popup += `<br>Elev: ${s.elev_m} m`;
    if (s.reliability != null) popup += `<br>Reliability: <b>${s.reliability.toFixed(0)}/100</b>`;
    popup += s.has_data
      ? '<br><span style="color:green;font-weight:bold">Data available</span>'
      : '<br><span style="color:gray">No data</span>';
    marker.bindPopup(popup);
    markerLayer.addLayer(marker);
  }
}

export function clearHeatmap() {
  if (heatLayer) {
    map.removeLayer(heatLayer);
    heatLayer = null;
  }
}

export function clearWindVectors() {
  lastVectorPoints = null;
  lastWindField = null;
  hideHover();
  if (vectorCtx && vectorCanvas) {
    vectorCtx.clearRect(0, 0, vectorCanvas.width, vectorCanvas.height);
  }
}

export function plotWindVectors(
  points: HeatmapFrame['points'],
  speedKey: string = 'g11',
  opts?: { arrows?: boolean; streamlines?: boolean; alpha?: number; width?: number },
) {
  ensureVectorCanvas();
  lastVectorPoints = points;
  lastWindField = buildWindField(points, speedKey);

  windOverlayOpts = {
    arrows: opts?.arrows ?? true,
    streamlines: opts?.streamlines ?? false,
    alpha: opts?.alpha ?? windOverlayOpts.alpha,
    width: opts?.width ?? windOverlayOpts.width,
  };
  redrawWindVectors();
}

export function plotHeatmapFrame(
  points: HeatmapFrame['points'],
  heightKey: string = 'g11',
  opts?: { opacity?: number },
) {
  clearHeatmap();
  const heatData: [number, number, number][] = [];
  for (const p of points) {
    const val = (p as Record<string, number>)[heightKey] ?? 0;
    if (val > 0) {
      // Linear normalization for accurate color mapping
      const normalized = Math.min(val / HEATMAP_MAX, 1);
      // Apply mild gamma (0.7) for better mid-range visibility without distorting colors
      const intensity = Math.pow(normalized, 0.7);
      heatData.push([p.lat, p.lon, intensity]);
    }
  }
  if (heatData.length === 0) return;

  if ((L as unknown as Record<string, unknown>).heatLayer) {
    const opacity = opts?.opacity != null ? clamp01(opts.opacity) : 0.95;
    heatLayer = (L as unknown as { heatLayer: (data: [number, number, number][], opts: Record<string, unknown>) => L.Layer }).heatLayer(heatData, {
      radius: 28,
      blur: 18,
      maxZoom: 14,
      max: 1.0,
      minOpacity: opacity,
      gradient: HEATMAP_GRADIENT,
      pane: 'heatmapPane',
    });
    heatLayer.addTo(map);

    // Some builds of leaflet.heat ignore `pane`; force canvas to front.
    const anyLayer = heatLayer as unknown as { _canvas?: HTMLCanvasElement };
    if (anyLayer?._canvas) {
      anyLayer._canvas.style.zIndex = '650';
      anyLayer._canvas.style.pointerEvents = 'none';
      anyLayer._canvas.style.opacity = String(opacity);
    }
  }
}
