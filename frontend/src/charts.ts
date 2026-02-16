/** Chart module — Plotly.js time series, wind rose, Weibull, gust, profile, heatmap. */

import Plotly from 'plotly.js-dist-min';
import type {
  TimeseriesData, TopWind,
  WindRoseData, WeibullData, GustAnalysisData,
  HeightProfileData, SourceHeatmapData, ModelComparisonData,
} from './api';
import { getColor } from './colors';

// ── XEMA station names mapping ──
const XEMA_NAMES: Record<string, string> = {
  'XV': 'Sant Cugat del Vallès',
  'XC': 'Castellbisbal',
  'YK': 'Terrassa',
  'XF': 'Sabadell',
  'D5': 'Barcelona Fabra',
  'X8': 'Barcelona Univ.',
  'X4': 'Barcelona Raval',
  'VY': 'Viladecavalls',
  'D3': 'Vallirana',
  'YO': 'Sant Sadurní',
  'XL': 'el Prat',
  'Y7': 'Port BCN Bocana',
  'YQ': 'Port BCN ZAL',
  'D2': 'Vacarisses',
  'VU': 'Rellinars',
  'VV': 'Sant Llorenç',
  'X9': 'Caldes Montbui',
  'XG': 'Parets Vallès',
  'WU': 'Badalona',
  'UF': 'Garraf Rascler',
  'CE': 'Hostalets Pierola',
  'WN': 'Montserrat',
  'YY': 'Viladecans',
  'YM': 'Granollers',
};

// ── Convert source name to display label ──
function getSourceLabel(source: string, maxLength: number = 22): string {
  if (source.startsWith('XEMA_')) {
    const code = source.replace('XEMA_', '');
    const name = XEMA_NAMES[code] || code;
    return name.length > maxLength ? name.slice(0, maxLength - 1) + '…' : name;
  }
  if (source.startsWith('METAR_')) {
    return source.replace('METAR_', '');
  }
  return source.length > maxLength ? source.slice(0, maxLength - 1) + '…' : source;
}

// ── Classify a source name ──
function classifySource(name: string): 'measured' | 'modeled' {
  if (name.startsWith('METAR_') || name.startsWith('XEMA_') ||
      name.startsWith('SYNOP_') || name.startsWith('Meteoclimatic')) {
    return 'measured';
  }
  return 'modeled';
}

const BASE_LAYOUT: Partial<Plotly.Layout> = {
  font: { family: 'Segoe UI, sans-serif', size: 10 },
  margin: { l: 55, r: 20, t: 30, b: 50 },
  paper_bgcolor: 'white',
  plot_bgcolor: '#fafafa',
  legend: { orientation: 'h', y: -0.22, font: { size: 9 } },
  xaxis: {
    type: 'date',
    gridcolor: '#e0e0e0',
    tickformat: '%H:%M',
    dtick: 3600000 * 2,
    title: { text: 'Time (UTC)', font: { size: 10 } },
  },
  yaxis: { gridcolor: '#e0e0e0', title: { text: 'km/h', font: { size: 10 } } },
};

function thresholdShapes(): Partial<Plotly.Shape>[] {
  return [
    { type: 'rect', x0: 0, x1: 1, xref: 'paper', y0: 80, y1: 100,
      fillcolor: 'rgba(227,116,0,0.08)', line: { width: 0 } },
    { type: 'line', x0: 0, x1: 1, xref: 'paper', y0: 80, y1: 80,
      line: { color: '#e37400', width: 1.5, dash: 'dash' } },
    { type: 'rect', x0: 0, x1: 1, xref: 'paper', y0: 100, y1: 160,
      fillcolor: 'rgba(217,48,37,0.06)', line: { width: 0 } },
    { type: 'line', x0: 0, x1: 1, xref: 'paper', y0: 100, y1: 100,
      line: { color: '#d93025', width: 2, dash: 'dot' } },
  ];
}

// ═══════════════════════════════════════════════════════════════════════════
//  Timeseries — with Measured (solid) vs Modeled (dashed) visual distinction
// ═══════════════════════════════════════════════════════════════════════════

export function plotTimeseries(
  containerId: string,
  data: TimeseriesData,
  height: number = 11,
  metric: 'sustained' | 'gust' = 'gust',
) {
  const traces: Plotly.Data[] = [];
  const prefix = metric === 'gust' ? 'g' : 's';
  const key = `${prefix}${height}` as keyof TimeseriesData[string];

  for (const [source, series] of Object.entries(data)) {
    const vals = series[key] as (number | null)[];
    if (!vals || vals.every(v => v === null)) continue;

    const cat = classifySource(source);

    traces.push({
      name: getSourceLabel(source),
      x: series.times,
      y: vals,
      type: 'scatter',
      mode: 'lines',
      line: {
        color: getColor(source),
        width: cat === 'measured' ? 2.5 : 1.2,
        dash: 'solid',
      },
      // Projected shown by default; measured hidden by default.
      visible: cat === 'measured' ? 'legendonly' : true,
      // Avoid gaps from missing samples in projected sources.
      connectgaps: cat === 'modeled',
    });
  }

  const layout: Partial<Plotly.Layout> = {
    ...BASE_LAYOUT,
    legend: {
      orientation: 'v',
      x: 1.02,
      y: 1,
      xanchor: 'left',
      font: { size: 9 },
      groupclick: 'toggleitem',
    },
    margin: { l: 55, r: 180, t: 30, b: 50 },
    shapes: thresholdShapes() as Plotly.Layout['shapes'],
    yaxis: {
      ...BASE_LAYOUT.yaxis,
      title: { text: `${metric === 'gust' ? 'Gust' : 'Sustained'} ${height}m (km/h)` },
    },
  };

  Plotly.newPlot(containerId, traces, layout, { responsive: true });
}

// ═══════════════════════════════════════════════════════════════════════════
//  Top Winds bar chart
// ═══════════════════════════════════════════════════════════════════════════

export function plotTopWinds(containerId: string, data: TopWind[], height: number = 11) {
  const sorted = [...data].sort((a, b) => (b[`max_g${height}` as keyof TopWind] as number ?? 0) - (a[`max_g${height}` as keyof TopWind] as number ?? 0));
  const labels = sorted.map(d => getSourceLabel(d.source, 18));

  const traces: Plotly.Data[] = [
    {
      name: `Sustained ${height}m`,
      x: labels,
      y: sorted.map(d => (d as unknown as Record<string, number>)[`max_s${height}`] ?? 0),
      type: 'bar',
      marker: { color: '#3498db' },
    },
    {
      name: `Gust ${height}m`,
      x: labels,
      y: sorted.map(d => (d as unknown as Record<string, number>)[`max_g${height}`] ?? 0),
      type: 'bar',
      marker: { color: '#e74c3c' },
    },
  ];

  const layout: Partial<Plotly.Layout> = {
    font: { family: 'Segoe UI, sans-serif', size: 10 },
    margin: { l: 50, r: 10, t: 10, b: 100 },
    paper_bgcolor: 'white',
    plot_bgcolor: '#fafafa',
    barmode: 'group',
    legend: { orientation: 'h', y: 1.05, font: { size: 9 } },
    xaxis: { tickangle: -45, tickfont: { size: 8 } },
    yaxis: { gridcolor: '#e0e0e0', title: { text: 'km/h', font: { size: 10 } } },
    shapes: [
      { type: 'line', x0: -0.5, x1: labels.length - 0.5, y0: 80, y1: 80,
        line: { color: '#e37400', width: 1, dash: 'dash' } },
      { type: 'line', x0: -0.5, x1: labels.length - 0.5, y0: 100, y1: 100,
        line: { color: '#d93025', width: 1.5, dash: 'dot' } },
    ] as Plotly.Layout['shapes'],
  };

  Plotly.newPlot(containerId, traces, layout, { responsive: true });
}

// ═══════════════════════════════════════════════════════════════════════════
//  Wind Rose — stacked barpolar
// ═══════════════════════════════════════════════════════════════════════════

const ROSE_COLORS = [
  '#a8d5ff', '#74b9ff', '#3498db', '#2ecc71',
  '#f1c40f', '#e67e22', '#e74c3c', '#8e44ad', '#2c3e50',
];

export function plotWindRose(containerId: string, data: WindRoseData, title?: string) {
  if (!data || !data.frequencies) return;

  const traces: Plotly.Data[] = [];
  for (let b = 0; b < data.speed_bins.length; b++) {
    traces.push({
      type: 'barpolar',
      name: data.speed_bins[b] + ' m/s',
      r: data.frequencies.map(row => row[b] ?? 0),
      theta: data.directions,
      marker: { color: ROSE_COLORS[b % ROSE_COLORS.length] },
    } as Plotly.Data);
  }

  const layout: Partial<Plotly.Layout> = {
    font: { family: 'Segoe UI, sans-serif', size: 10 },
    margin: { l: 40, r: 40, t: 40, b: 40 },
    paper_bgcolor: 'white',
    showlegend: true,
    legend: { font: { size: 8 }, orientation: 'h', y: -0.1 },
    title: title ? { text: `${title} (calm: ${data.calm_pct}%)`, font: { size: 12 } } : undefined,
    polar: {
      radialaxis: { ticksuffix: '%', angle: 45, dtick: 5, showline: false, tickfont: { size: 8 } },
      angularaxis: { direction: 'clockwise', rotation: 90, tickfont: { size: 9 } },
    } as unknown as Plotly.Layout['polar'],
    barmode: 'stack',
  };

  Plotly.newPlot(containerId, traces, layout, { responsive: true });
}

// ═══════════════════════════════════════════════════════════════════════════
//  Weibull Distribution — histogram + PDF curves + percentile lines
// ═══════════════════════════════════════════════════════════════════════════

export function plotWeibull(containerId: string, data: WeibullData) {
  if (!data || data.insufficient_data) {
    const el = document.getElementById(containerId);
    if (el) el.innerHTML = '<p class="text-muted" style="padding:20px">Insufficient data for Weibull fit</p>';
    return;
  }

  // Histogram bars (observed distribution)
  const binCenters = data.hist_edges.slice(0, -1).map((e, i) => (e + data.hist_edges[i + 1]) / 2);
  const binWidth = data.hist_edges.length > 1 ? data.hist_edges[1] - data.hist_edges[0] : 0.5;

  const traces: Plotly.Data[] = [
    {
      name: 'Observed',
      x: binCenters,
      y: data.hist_counts,
      type: 'bar',
      width: Array(binCenters.length).fill(binWidth * 0.9),
      marker: { color: 'rgba(52,152,219,0.5)', line: { color: '#3498db', width: 1 } },
    },
    {
      name: `Weibull (k=${data.k}, λ=${data.lambda_})`,
      x: data.x,
      y: data.pdf_weibull,
      type: 'scatter',
      mode: 'lines',
      line: { color: '#e74c3c', width: 2.5 },
    },
    {
      name: 'Rayleigh',
      x: data.x,
      y: data.pdf_rayleigh,
      type: 'scatter',
      mode: 'lines',
      line: { color: '#2ecc71', width: 2, dash: 'dash' },
    },
  ];

  const shapes: Partial<Plotly.Shape>[] = [
    { type: 'line', x0: data.p50_ms, x1: data.p50_ms, y0: 0, y1: 1, yref: 'paper',
      line: { color: '#3498db', width: 1.5, dash: 'dot' } },
    { type: 'line', x0: data.p90_ms, x1: data.p90_ms, y0: 0, y1: 1, yref: 'paper',
      line: { color: '#e67e22', width: 1.5, dash: 'dot' } },
    { type: 'line', x0: data.p95_ms, x1: data.p95_ms, y0: 0, y1: 1, yref: 'paper',
      line: { color: '#e74c3c', width: 1.5, dash: 'dot' } },
  ];

  const annotations: Partial<Plotly.Annotations>[] = [
    { x: data.p50_ms, y: 1, yref: 'paper', text: 'P50', showarrow: false, font: { size: 9, color: '#3498db' }, yanchor: 'bottom' },
    { x: data.p90_ms, y: 1, yref: 'paper', text: 'P90', showarrow: false, font: { size: 9, color: '#e67e22' }, yanchor: 'bottom' },
    { x: data.p95_ms, y: 1, yref: 'paper', text: 'P95', showarrow: false, font: { size: 9, color: '#e74c3c' }, yanchor: 'bottom' },
  ];

  const layout: Partial<Plotly.Layout> = {
    font: { family: 'Segoe UI, sans-serif', size: 10 },
    margin: { l: 55, r: 20, t: 35, b: 50 },
    paper_bgcolor: 'white',
    plot_bgcolor: '#fafafa',
    legend: { orientation: 'h', y: -0.2, font: { size: 9 } },
    xaxis: { title: { text: 'Wind Speed (m/s)', font: { size: 10 } }, gridcolor: '#e0e0e0' },
    yaxis: { title: { text: 'Probability Density', font: { size: 10 } }, gridcolor: '#e0e0e0' },
    shapes: shapes as Plotly.Layout['shapes'],
    annotations: annotations as Plotly.Layout['annotations'],
    title: { text: `n=${data.n_samples ?? 0} | mean=${data.mean_ms ?? 0} m/s`, font: { size: 11 } },
  };

  Plotly.newPlot(containerId, traces, layout, { responsive: true });
}

// ═══════════════════════════════════════════════════════════════════════════
//  Gust Analysis — scatter (sustained vs gust) + GF histogram
// ═══════════════════════════════════════════════════════════════════════════

export function plotGustScatter(containerId: string, data: GustAnalysisData) {
  if (!data || data.insufficient_data) {
    const el = document.getElementById(containerId);
    if (el) el.innerHTML = '<p class="text-muted" style="padding:20px">Insufficient gust data</p>';
    return;
  }

  const maxVal = Math.max(...data.scatter_gust, ...data.scatter_sustained) * 1.1;

  const traces: Plotly.Data[] = [
    {
      name: 'Observations',
      x: data.scatter_sustained,
      y: data.scatter_gust,
      type: 'scatter',
      mode: 'markers',
      marker: { color: '#3498db', size: 4, opacity: 0.6 },
    },
    {
      name: '1:1 line',
      x: [0, maxVal],
      y: [0, maxVal],
      type: 'scatter',
      mode: 'lines',
      line: { color: '#bdc3c7', width: 1, dash: 'dash' },
    },
    {
      name: `GF=${data.gf_stats.mean.toFixed(2)}`,
      x: [0, maxVal],
      y: [0, maxVal * data.gf_stats.mean],
      type: 'scatter',
      mode: 'lines',
      line: { color: '#e74c3c', width: 2 },
    },
  ];

  const layout: Partial<Plotly.Layout> = {
    font: { family: 'Segoe UI, sans-serif', size: 10 },
    margin: { l: 55, r: 20, t: 35, b: 55 },
    paper_bgcolor: 'white',
    plot_bgcolor: '#fafafa',
    legend: { orientation: 'h', y: -0.25, font: { size: 9 } },
    xaxis: { title: { text: 'Sustained (km/h)', font: { size: 10 } }, gridcolor: '#e0e0e0' },
    yaxis: { title: { text: 'Gust (km/h)', font: { size: 10 } }, gridcolor: '#e0e0e0' },
    title: { text: `Gust Factor: μ=${data.gf_stats.mean.toFixed(2)}, max=${data.gf_stats.max.toFixed(2)}`, font: { size: 11 } },
  };

  Plotly.newPlot(containerId, traces, layout, { responsive: true });
}

export function plotGustHistogram(containerId: string, data: GustAnalysisData) {
  if (!data || data.insufficient_data) return;

  const binCenters = data.hist_edges.slice(0, -1).map((e, i) => (e + data.hist_edges[i + 1]) / 2);
  const binWidth = data.hist_edges.length > 1 ? data.hist_edges[1] - data.hist_edges[0] : 0.1;

  const traces: Plotly.Data[] = [{
    x: binCenters,
    y: data.hist_counts,
    type: 'bar',
    width: Array(binCenters.length).fill(binWidth * 0.9),
    marker: { color: 'rgba(231,76,60,0.6)', line: { color: '#e74c3c', width: 1 } },
    name: 'GF Distribution',
  }];

  const layout: Partial<Plotly.Layout> = {
    font: { family: 'Segoe UI, sans-serif', size: 10 },
    margin: { l: 50, r: 20, t: 10, b: 50 },
    paper_bgcolor: 'white',
    plot_bgcolor: '#fafafa',
    xaxis: { title: { text: 'Gust Factor', font: { size: 10 } }, gridcolor: '#e0e0e0' },
    yaxis: { title: { text: 'Count', font: { size: 10 } }, gridcolor: '#e0e0e0' },
    shapes: [
      { type: 'line', x0: data.gf_stats.median, x1: data.gf_stats.median, y0: 0, y1: 1, yref: 'paper',
        line: { color: '#2c3e50', width: 2, dash: 'dash' } },
    ] as Plotly.Layout['shapes'],
    showlegend: false,
  };

  Plotly.newPlot(containerId, traces, layout, { responsive: true });
}

// ═══════════════════════════════════════════════════════════════════════════
//  Height Profile — vertical speed profile with P10/P90 envelope
// ═══════════════════════════════════════════════════════════════════════════

export function plotHeightProfile(containerId: string, data: HeightProfileData) {
  if (!data || data.insufficient_data) {
    const el = document.getElementById(containerId);
    if (el) el.innerHTML = '<p class="text-muted" style="padding:20px">Insufficient data for profile</p>';
    return;
  }

  const traces: Plotly.Data[] = [
    // P10-P90 envelope (fill between)
    {
      name: 'P90',
      x: data.p90_kmh,
      y: data.heights,
      type: 'scatter',
      mode: 'lines',
      line: { color: 'rgba(52,152,219,0.3)', width: 0 },
      showlegend: false,
    },
    {
      name: 'P10-P90 Envelope',
      x: data.p10_kmh,
      y: data.heights,
      type: 'scatter',
      mode: 'lines',
      fill: 'tonextx',
      fillcolor: 'rgba(52,152,219,0.15)',
      line: { color: 'rgba(52,152,219,0.3)', width: 0 },
    },
    // Mean profile
    {
      name: 'Mean Profile',
      x: data.mean_kmh,
      y: data.heights,
      type: 'scatter',
      mode: 'lines+markers',
      line: { color: '#e74c3c', width: 2.5 },
      marker: { size: 5 },
    },
  ];

  const layout: Partial<Plotly.Layout> = {
    font: { family: 'Segoe UI, sans-serif', size: 10 },
    margin: { l: 55, r: 20, t: 10, b: 50 },
    paper_bgcolor: 'white',
    plot_bgcolor: '#fafafa',
    legend: { orientation: 'h', y: -0.2, font: { size: 9 } },
    xaxis: { title: { text: 'Wind Speed (km/h)', font: { size: 10 } }, gridcolor: '#e0e0e0' },
    yaxis: { title: { text: 'Height (m)', font: { size: 10 } }, gridcolor: '#e0e0e0', type: 'log', dtick: 'D1' },
    shapes: [
      { type: 'line', x0: 0, x1: 1, xref: 'paper', y0: 10, y1: 10,
        line: { color: '#d93025', width: 1.5, dash: 'dot' } },
    ] as Plotly.Layout['shapes'],
    annotations: [
      { x: 1, xref: 'paper', y: 10, text: '10m reference', showarrow: false,
        font: { size: 8, color: '#d93025' }, xanchor: 'right' },
    ] as Plotly.Layout['annotations'],
  };

  Plotly.newPlot(containerId, traces, layout, { responsive: true });
}

// ═══════════════════════════════════════════════════════════════════════════
//  Source Heatmap — hour × source matrix
// ═══════════════════════════════════════════════════════════════════════════

export function plotSourceHeatmap(containerId: string, data: SourceHeatmapData) {
  if (!data || !data.matrix || data.matrix.length === 0) return;

  // Compute min/max for proper color normalization
  const flatValues = data.matrix.flat().filter(v => v !== null && v !== undefined) as number[];
  const zmin = flatValues.length > 0 ? Math.min(...flatValues) : 0;
  const zmax = flatValues.length > 0 ? Math.max(...flatValues) : 100;

  const traces: Plotly.Data[] = [{
    z: data.matrix,
    x: data.hours.map(h => `${String(h).padStart(2, '0')}:00`),
    y: data.sources,
    type: 'heatmap',
    colorscale: [
      [0, '#f0f9ff'],
      [0.25, '#3b82f6'],
      [0.5, '#22c55e'],
      [0.75, '#f59e0b'],
      [1, '#dc2626'],
    ],
    zmin: zmin,
    zmax: zmax,
    colorbar: { title: { text: 'km/h', font: { size: 10 } }, thickness: 15, len: 0.9 },
    hoverongaps: false,
  } as Plotly.Data];

  const layout: Partial<Plotly.Layout> = {
    font: { family: 'Segoe UI, sans-serif', size: 10 },
    margin: { l: 160, r: 20, t: 10, b: 50 },
    paper_bgcolor: 'white',
    plot_bgcolor: '#fafafa',
    xaxis: { title: { text: 'Hour (UTC)', font: { size: 10 } }, tickangle: -45, tickfont: { size: 8 } },
    yaxis: { tickfont: { size: 8 }, automargin: true },
  };

  Plotly.newPlot(containerId, traces, layout, { responsive: true });
}

// ═══════════════════════════════════════════════════════════════════════════
//  Model Comparison — measured (solid) vs modeled (dashed) overlay
// ═══════════════════════════════════════════════════════════════════════════

export function plotModelComparison(containerId: string, data: ModelComparisonData) {
  if (!data) return;

  const traces: Plotly.Data[] = [];

  // Measured sources — solid bold lines
  for (const [src, ts] of Object.entries(data.measured)) {
    if (!ts.gusts || ts.gusts.every(v => v === null)) continue;
    traces.push({
      name: `${src} (Measured)`,
      x: ts.times,
      y: ts.gusts,
      type: 'scatter',
      mode: 'lines',
      line: { color: getColor(src), width: 2.5 },
      legendgroup: 'measured',
    });
  }

  // Modeled sources — dashed lighter lines
  for (const [src, ts] of Object.entries(data.modeled)) {
    if (!ts.gusts || ts.gusts.every(v => v === null)) continue;
    traces.push({
      name: `${src} (Projected)`,
      x: ts.times,
      y: ts.gusts,
      type: 'scatter',
      mode: 'lines',
      line: { color: getColor(src), width: 1.2, dash: 'dash' },
      legendgroup: 'modeled',
    });
  }

  const layout: Partial<Plotly.Layout> = {
    ...BASE_LAYOUT,
    shapes: thresholdShapes() as Plotly.Layout['shapes'],
    title: { text: 'Measured vs Projected at Target', font: { size: 12 } },
    yaxis: { ...BASE_LAYOUT.yaxis, title: { text: 'Gust (km/h)' } },
  };

  Plotly.newPlot(containerId, traces, layout, { responsive: true });
}
