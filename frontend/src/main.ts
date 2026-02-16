/** WindScout — Main entry point */

import './style.css';
import {
  createAnalysis,
  getAnalysis,
  getStatistics,
  getMethodology,
  exportUrl,
  type FullAnalysis,
  type Statistics,
  type MethodologyData,
  type SourceStatEntry,
} from './api';
import { initMap, setTarget, plotStations, plotHeatmapFrame, clearHeatmap, plotWindVectors, clearWindVectors } from './map';
import {
  plotTimeseries, plotTopWinds,
  plotWindRose, plotWeibull, plotGustScatter,
  plotHeightProfile, plotSourceHeatmap,
} from './charts';
import { typeBadgeClass } from './colors';
import { exportPdfReport } from './pdf-export';

// ── DOM refs ──
const inputLat = document.getElementById('input-lat') as HTMLInputElement;
const inputLon = document.getElementById('input-lon') as HTMLInputElement;
const inputDate = document.getElementById('input-date') as HTMLInputElement;
const inputHeight = document.getElementById('input-height') as HTMLSelectElement;
const btnAnalyze = document.getElementById('btn-analyze') as HTMLButtonElement;
const btnExport = document.getElementById('btn-export-csv') as HTMLButtonElement;
const btnExportPdf = document.getElementById('btn-export-pdf') as HTMLButtonElement;
const pdfProgress = document.getElementById('pdf-progress') as HTMLSpanElement;
const statusText = document.getElementById('status-text') as HTMLSpanElement;

const heatmapControls = document.getElementById('heatmap-controls') as HTMLDivElement;
const heatmapModelSelect = document.getElementById('heatmap-model') as HTMLSelectElement;
const heatmapSlider = document.getElementById('heatmap-slider') as HTMLInputElement;
const heatmapTimeLabel = document.getElementById('heatmap-time') as HTMLSpanElement;
const heatmapPlayBtn = document.getElementById('heatmap-play') as HTMLButtonElement;
const toggleHeatmap = document.getElementById('toggle-heatmap') as HTMLInputElement;
const toggleVectors = document.getElementById('toggle-vectors') as HTMLInputElement;
const toggleStreamlines = document.getElementById('toggle-streamlines') as HTMLInputElement;

const inputHeatmapAlpha = document.getElementById('heatmap-alpha') as HTMLInputElement;
const inputVectorAlpha = document.getElementById('vector-alpha') as HTMLInputElement;
const inputVectorWidth = document.getElementById('vector-width') as HTMLInputElement;

const mapLegend = document.getElementById('map-legend') as HTMLElement;
const mapLegendToggle = document.getElementById('map-legend-toggle') as HTMLButtonElement;

const togglePeakMeasured = document.getElementById('toggle-peak-measured') as HTMLInputElement | null;
const togglePeakProjected = document.getElementById('toggle-peak-projected') as HTMLInputElement | null;
const toggleWeibull = document.getElementById('toggle-weibull') as HTMLInputElement | null;
const toggleGustAnalysis = document.getElementById('toggle-gust-analysis') as HTMLInputElement | null;
const toggleWindProfile = document.getElementById('toggle-wind-profile') as HTMLInputElement | null;

let currentAnalysis: FullAnalysis | null = null;
let currentStats: Statistics | null = null;
let currentMethodology: MethodologyData | null = null;
let currentAnalysisId: string | null = null;
let heatmapTimer: ReturnType<typeof setInterval> | null = null;
let heatmapPlaying = false;
let heatmapEnabled = true;
let vectorsEnabled = true;
let streamlinesEnabled = false;

let heatmapAlpha = parseFloat(inputHeatmapAlpha.value);
let vectorAlpha = parseFloat(inputVectorAlpha.value);
let vectorWidth = parseInt(inputVectorWidth.value);

// ── Initialize map ──
initMap('map');
setTarget(parseFloat(inputLat.value), parseFloat(inputLon.value));

// ── Event handlers ──
btnAnalyze.addEventListener('click', runAnalysis);
btnExport.addEventListener('click', () => {
  if (currentAnalysisId) window.open(exportUrl(currentAnalysisId, 'csv'), '_blank');
});
btnExportPdf.addEventListener('click', async () => {
  if (!currentAnalysis) return;
  btnExportPdf.disabled = true;
  pdfProgress.style.display = 'inline';
  pdfProgress.textContent = 'Preparing report...';
  try {
    const height = parseInt(inputHeight.value);
    await exportPdfReport(currentAnalysis, currentStats, currentMethodology, height, (_pct, msg) => {
      pdfProgress.textContent = msg;
    });
  } catch (err) {
    pdfProgress.textContent = `PDF error: ${err}`;
    console.error('PDF export failed:', err);
  } finally {
    btnExportPdf.disabled = false;
    setTimeout(() => { pdfProgress.style.display = 'none'; }, 4000);
  }
});
inputHeight.addEventListener('change', () => {
  if (currentAnalysis) renderCharts(currentAnalysis);
  if (currentStats) renderStatistics(currentStats);
});

togglePeakMeasured?.addEventListener('change', () => {
  if (currentAnalysis) renderCharts(currentAnalysis);
});
togglePeakProjected?.addEventListener('change', () => {
  if (currentAnalysis) renderCharts(currentAnalysis);
});

toggleWeibull?.addEventListener('change', () => {
  const section = document.querySelector('#section-weibull');
  if (section) section.classList.toggle('hidden', !toggleWeibull.checked);
});
toggleGustAnalysis?.addEventListener('change', () => {
  const section = document.querySelector('#section-gust');
  if (section) section.classList.toggle('hidden', !toggleGustAnalysis.checked);
});
toggleWindProfile?.addEventListener('change', () => {
  const section = document.querySelector('#section-profile');
  if (section) section.classList.toggle('hidden', !toggleWindProfile.checked);
});

heatmapModelSelect.addEventListener('change', onHeatmapModelChange);
heatmapSlider.addEventListener('input', onHeatmapSliderChange);
heatmapPlayBtn.addEventListener('click', toggleHeatmapPlay);

toggleHeatmap.addEventListener('change', () => {
  heatmapEnabled = toggleHeatmap.checked;
  if (!heatmapEnabled) {
    stopHeatmapPlay();
    clearHeatmap();
  }
  onHeatmapSliderChange();
});
toggleVectors.addEventListener('change', () => {
  vectorsEnabled = toggleVectors.checked;
  if (!vectorsEnabled && !streamlinesEnabled) clearWindVectors();
  onHeatmapSliderChange();
});
toggleStreamlines.addEventListener('change', () => {
  streamlinesEnabled = toggleStreamlines.checked;
  if (!vectorsEnabled && !streamlinesEnabled) clearWindVectors();
  onHeatmapSliderChange();
});

inputHeatmapAlpha.addEventListener('input', () => {
  heatmapAlpha = parseFloat(inputHeatmapAlpha.value);
  onHeatmapSliderChange();
});
inputVectorAlpha.addEventListener('input', () => {
  vectorAlpha = parseFloat(inputVectorAlpha.value);
  onHeatmapSliderChange();
});
inputVectorWidth.addEventListener('input', () => {
  vectorWidth = parseInt(inputVectorWidth.value);
  onHeatmapSliderChange();
});

mapLegendToggle.addEventListener('click', () => {
  mapLegend.classList.toggle('collapsed');
});

function setStatus(msg: string) {
  statusText.textContent = msg;
}

// ═══════════════════════════════════════════════════════════════════════════
//  Analysis pipeline
// ═══════════════════════════════════════════════════════════════════════════

async function runAnalysis() {
  const lat = parseFloat(inputLat.value);
  const lon = parseFloat(inputLon.value);
  const date = inputDate.value;
  const height = parseInt(inputHeight.value);

  if (isNaN(lat) || isNaN(lon) || !date) {
    setStatus('Please fill in lat, lon, and date.');
    return;
  }

  btnAnalyze.disabled = true;
  setStatus('Running analysis... this may take a few minutes.');
  setTarget(lat, lon);

  try {
    const resp = await createAnalysis({ lat, lon, date, target_height_m: height, include_grid: true });
    setStatus(`Analysis created (${resp.analysis_id}). Fetching results...`);

    const full = await getAnalysis(resp.analysis_id);
    currentAnalysis = full;
    currentAnalysisId = resp.analysis_id;

    renderAll(full);

    // Fetch statistics + methodology in parallel
    setStatus('Loading analysis charts...');
    const [stats, methodology] = await Promise.all([
      getStatistics(resp.analysis_id).catch(() => null),
      getMethodology(resp.analysis_id).catch(() => null),
    ]);

    currentStats = stats;
    currentMethodology = methodology;

    if (stats) renderStatistics(stats);
    if (methodology) renderMethodology(methodology);
    renderVerdict(full, stats);

    btnExport.disabled = false;
    btnExportPdf.disabled = false;
    const nSources = Object.keys(full.timeseries).length;
    setStatus(`Analysis complete — ${nSources} sources, ${full.stations.length} stations`);

  } catch (err) {
    setStatus(`Error: ${err}`);
    console.error(err);
  } finally {
    btnAnalyze.disabled = false;
  }
}

// ═══════════════════════════════════════════════════════════════════════════
//  Render functions
// ═══════════════════════════════════════════════════════════════════════════

function renderAll(data: FullAnalysis) {
  plotStations(data.stations);
  renderCharts(data);
  renderStationTable(data.stations);
  setupHeatmapControls(data);
}

function renderCharts(data: FullAnalysis) {
  const height = parseInt(inputHeight.value);
  plotTimeseries('chart-timeseries', data.timeseries, height, 'gust');

  const includeMeasured = togglePeakMeasured?.checked ?? true;
  const includeProjected = togglePeakProjected?.checked ?? true;
  const filteredTop = filterTopWinds(data.top_winds, includeMeasured, includeProjected);
  plotTopWinds('chart-top-winds', filteredTop, height);
}

function classifySource(name: string): 'measured' | 'projected' {
  if (name.startsWith('METAR_') || name.startsWith('XEMA_') || name.startsWith('SYNOP_') || name.startsWith('Meteoclimatic')) {
    return 'measured';
  }
  return 'projected';
}

function filterTopWinds(top: FullAnalysis['top_winds'], includeMeasured: boolean, includeProjected: boolean) {
  if (includeMeasured && includeProjected) return top;
  if (!includeMeasured && !includeProjected) return [];

  return top.filter(row => {
    const cat = classifySource(row.source);
    return cat === 'measured' ? includeMeasured : includeProjected;
  });
}

function renderStatistics(stats: Statistics) {
  // Wind Rose
  if (stats.wind_rose_ensemble) {
    plotWindRose('chart-wind-rose', stats.wind_rose_ensemble, 'Ensemble');
  }

  // Weibull - hidden by default
  const weibullSection = document.querySelector('#section-weibull');
  if (stats.weibull && weibullSection) {
    plotWeibull('chart-weibull', stats.weibull);
    weibullSection.classList.toggle('hidden', !(toggleWeibull?.checked ?? false));
  }

  // Gust Analysis - hidden by default
  const gustSection = document.querySelector('#section-gust');
  if (stats.gust_analysis && gustSection) {
    plotGustScatter('chart-gust-scatter', stats.gust_analysis);
    gustSection.classList.toggle('hidden', !(toggleGustAnalysis?.checked ?? false));
  }

  // Height Profile - hidden by default
  const profileSection = document.querySelector('#section-profile');
  if (stats.height_profile && profileSection) {
    plotHeightProfile('chart-profile', stats.height_profile);
    profileSection.classList.toggle('hidden', !(toggleWindProfile?.checked ?? false));
  }

  // Source Heatmap
  if (stats.source_heatmap) {
    plotSourceHeatmap('chart-source-heatmap', stats.source_heatmap);
  }

  // Source Statistics Table
  if (stats.source_statistics) {
    renderSourceStatsTable(stats.source_statistics);
  }
}

function renderMethodology(m: MethodologyData) {
  const el = document.getElementById('methodology-content');
  if (!el) return;

  const sourcesHtml = m.sources.map(s => {
    const statusClass = s.status === 'active' ? 'text-success' : 'text-muted';
    return `<tr>
      <td>${s.name}</td>
      <td>${s.records}</td>
      <td class="${statusClass}">${s.status}</td>
    </tr>`;
  }).join('');

  const factorsHtml = Object.entries(m.height_factors).map(([h, f]) =>
    `<tr><td>${h}</td><td>${f.toFixed(4)}</td></tr>`
  ).join('');

  const limitationsHtml = m.limitations.length > 0
    ? `<ul>${m.limitations.map(l => `<li class="limitation">${l}</li>`).join('')}</ul>`
    : '<p style="color:var(--success)">No limitations detected.</p>';

  el.innerHTML = `
    <h4>Height Correction</h4>
    <div class="formula">${m.height_formula}</div>
    <p>Target height: <b>${m.target_height_m} m</b> | Roughness length z₀ = ${m.z0} m</p>
    <table style="margin:8px 0;font-size:12px;border-collapse:collapse">
      <tr><th style="text-align:left;padding:2px 8px">Height</th><th style="text-align:left;padding:2px 8px">Factor</th></tr>
      ${factorsHtml}
    </table>

    <h4>Data Sources (${m.n_stations} stations: ${m.n_measured} measured, ${m.n_modeled} modeled)</h4>
    <table style="width:100%;font-size:12px;border-collapse:collapse">
      <tr><th style="text-align:left;padding:3px 6px">Source</th><th style="text-align:left;padding:3px 6px">Records</th><th style="text-align:left;padding:3px 6px">Status</th></tr>
      ${sourcesHtml}
    </table>

    <h4>Limitations</h4>
    ${limitationsHtml}
  `;
}

function renderVerdict(full: FullAnalysis, stats: Statistics | null) {
  const el = document.getElementById('verdict-content');
  if (!el) return;

  const height = parseInt(inputHeight.value);
  const gKey = `max_g${height}`;
  const sKey = `max_s${height}`;

  let peakGust: { source: string; value: number } | null = null;
  let peakSust: { source: string; value: number } | null = null;

  for (const row of full.top_winds ?? []) {
    const g = (row as unknown as Record<string, number>)[gKey];
    const s = (row as unknown as Record<string, number>)[sKey];
    if (typeof g === 'number' && (peakGust == null || g > peakGust.value)) peakGust = { source: row.source, value: g };
    if (typeof s === 'number' && (peakSust == null || s > peakSust.value)) peakSust = { source: row.source, value: s };
  }

  const weibull = stats?.weibull;
  const p50 = weibull?.p50_ms != null ? (weibull.p50_ms * 3.6) : null;
  const p90 = weibull?.p90_ms != null ? (weibull.p90_ms * 3.6) : null;
  const p95 = weibull?.p95_ms != null ? (weibull.p95_ms * 3.6) : null;

  const parts: string[] = [];
  if (peakGust) parts.push(`<b>Peak gust (${height}m):</b> ${peakGust.value.toFixed(0)} km/h <span class="text-muted">(${peakGust.source})</span>`);
  if (peakSust) parts.push(`<b>Peak sustained (${height}m):</b> ${peakSust.value.toFixed(0)} km/h <span class="text-muted">(${peakSust.source})</span>`);

  if (weibull && !weibull.insufficient_data && p50 != null && p90 != null && p95 != null) {
    parts.push(`<b>Weibull (sustained, m/s):</b> k=${weibull.k}, λ=${weibull.lambda_} <span class="text-muted">(n=${weibull.n_samples})</span>`);
    parts.push(`<b>Typical sustained:</b> P50≈${p50.toFixed(0)} km/h, P90≈${p90.toFixed(0)} km/h, P95≈${p95.toFixed(0)} km/h`);
  } else {
    parts.push(`<span class="text-muted">Weibull summary unavailable (insufficient sustained-wind samples).</span>`);
  }

  el.innerHTML = `<div style="line-height:1.7">${parts.map(p => `<div>${p}</div>`).join('')}</div>`;
}

// ── Station table ──

function renderStationTable(stations: FullAnalysis['stations']) {
  const tbody = document.querySelector('#station-table tbody') as HTMLTableSectionElement;
  tbody.innerHTML = '';
  for (const s of stations) {
    const tr = document.createElement('tr');
    const badgeCls = typeBadgeClass(s.type);
    tr.innerHTML = `
      <td>${s.name}</td>
      <td><span class="badge ${badgeCls}">${s.type}</span></td>
      <td>${s.dist_km.toFixed(1)} km</td>
      <td>${s.reliability != null ? s.reliability.toFixed(0) + '/100' : '—'}</td>
      <td>${s.has_data ? '✓' : '—'}</td>
    `;
    tbody.appendChild(tr);
  }
}

// ── Source statistics table ──

function renderSourceStatsTable(data: SourceStatEntry[]) {
  const tbody = document.querySelector('#source-stats-table tbody') as HTMLTableSectionElement;
  if (!tbody) return;
  tbody.innerHTML = '';
  for (const s of data) {
    const tr = document.createElement('tr');
    const catBadge = s.category === 'measured'
      ? '<span class="badge badge-measured">Measured</span>'
      : '<span class="badge badge-modeled">Projected</span>';
    tr.innerHTML = `
      <td title="${s.source}">${s.source.length > 25 ? s.source.slice(0, 22) + '…' : s.source}</td>
      <td>${catBadge}</td>
      <td>${s.n_records}</td>
      <td>${s.gust_mean.toFixed(1)}</td>
      <td>${s.gust_max.toFixed(1)}</td>
      <td>${s.gust_p95.toFixed(1)}</td>
      <td>${s.sust_mean?.toFixed(1) ?? '—'}</td>
      <td>${s.gust_factor?.toFixed(2) ?? '—'}</td>
      <td>${s.turbulence_intensity?.toFixed(3) ?? '—'}</td>
      <td>${s.prevailing_dir ?? '—'}</td>
    `;
    tbody.appendChild(tr);
  }
}

// ═══════════════════════════════════════════════════════════════════════════
//  Heatmap controls
// ═══════════════════════════════════════════════════════════════════════════

function setupHeatmapControls(data: FullAnalysis) {
  const models = data.heatmap_models;
  if (!models || Object.keys(models).length === 0) {
    heatmapControls.classList.add('hidden');
    return;
  }

  heatmapControls.classList.remove('hidden');
  heatmapEnabled = true;
  vectorsEnabled = true;
  streamlinesEnabled = false;
  toggleHeatmap.checked = true;
  toggleVectors.checked = true;
  toggleStreamlines.checked = false;
  heatmapModelSelect.innerHTML = '';
  for (const model of Object.keys(models)) {
    const opt = document.createElement('option');
    opt.value = model;
    opt.textContent = model;
    heatmapModelSelect.appendChild(opt);
  }

  onHeatmapModelChange();
}

function onHeatmapModelChange() {
  stopHeatmapPlay();
  if (!currentAnalysis) return;
  const model = heatmapModelSelect.value;
  const frames = currentAnalysis.heatmap_models[model];
  if (!frames) return;

  const timestamps = Object.keys(frames).sort();
  heatmapSlider.max = String(timestamps.length - 1);
  heatmapSlider.value = '0';
  showHeatmapFrame(model, timestamps, 0);
}

function onHeatmapSliderChange() {
  if (!currentAnalysis) return;
  const model = heatmapModelSelect.value;
  const frames = currentAnalysis.heatmap_models[model];
  if (!frames) return;

  const timestamps = Object.keys(frames).sort();
  const idx = parseInt(heatmapSlider.value);
  showHeatmapFrame(model, timestamps, idx);
}

function showHeatmapFrame(model: string, timestamps: string[], idx: number) {
  if (!currentAnalysis || idx >= timestamps.length) return;

  const ts = timestamps[idx];
  const points = currentAnalysis.heatmap_models[model][ts];
  const time = ts.split('T')[1]?.substring(0, 5) ?? ts;
  heatmapTimeLabel.textContent = time;

  const heightKey = `g${inputHeight.value}`;
  const pts = points as Array<{ lat: number; lon: number; [k: string]: number }>;

  if (heatmapEnabled) {
    plotHeatmapFrame(pts, heightKey, { opacity: heatmapAlpha });
  } else {
    clearHeatmap();
  }

  if (vectorsEnabled) {
    plotWindVectors(pts, heightKey, { arrows: true, streamlines: streamlinesEnabled, alpha: vectorAlpha, width: vectorWidth });
  } else if (streamlinesEnabled) {
    plotWindVectors(pts, heightKey, { arrows: false, streamlines: true, alpha: vectorAlpha, width: vectorWidth });
  } else {
    clearWindVectors();
  }
}

function toggleHeatmapPlay() {
  if (heatmapPlaying) {
    stopHeatmapPlay();
  } else {
    startHeatmapPlay();
  }
}

function startHeatmapPlay() {
  if (!currentAnalysis) return;
  const model = heatmapModelSelect.value;
  const frames = currentAnalysis.heatmap_models[model];
  if (!frames) return;
  const timestamps = Object.keys(frames).sort();
  if (timestamps.length === 0) return;

  heatmapPlaying = true;
  heatmapPlayBtn.textContent = '⏸';

  heatmapTimer = setInterval(() => {
    let idx = parseInt(heatmapSlider.value) + 1;
    if (idx >= timestamps.length) idx = 0;
    heatmapSlider.value = String(idx);
    showHeatmapFrame(model, timestamps, idx);
  }, 400);
}

function stopHeatmapPlay() {
  heatmapPlaying = false;
  heatmapPlayBtn.textContent = '▶';
  if (heatmapTimer) {
    clearInterval(heatmapTimer);
    heatmapTimer = null;
  }
}
