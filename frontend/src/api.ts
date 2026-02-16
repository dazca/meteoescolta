/** WindScout API client */

const BASE = '';  // proxied via vite dev server

export interface AnalysisRequest {
  lat: number;
  lon: number;
  date: string;
  target_height_m?: number;
  include_grid?: boolean;
}

export interface AnalysisResponse {
  analysis_id: string;
  status: string;
  lat: number;
  lon: number;
  date: string;
}

export interface Station {
  name: string;
  type: string;
  lat: number;
  lon: number;
  dist_km: number;
  elev_m?: number;
  has_data: boolean;
  reliability?: number;
}

export interface TimeseriesData {
  [source: string]: {
    times: string[];
    s10: (number | null)[];
    s11: (number | null)[];
    s15: (number | null)[];
    s20: (number | null)[];
    g10: (number | null)[];
    g11: (number | null)[];
    g15: (number | null)[];
    g20: (number | null)[];
    dir: (number | null)[];
  };
}

export interface TopWind {
  source: string;
  max_s10?: number;
  max_s11?: number;
  max_s15?: number;
  max_s20?: number;
  max_g10?: number;
  max_g11?: number;
  max_g15?: number;
  max_g20?: number;
}

export interface HeatmapFrame {
  model: string;
  timestamp: string;
  points: Array<{
    lat: number; lon: number;
    g10?: number; g11?: number; g15?: number; g20?: number;
    s10?: number; s11?: number; s15?: number; s20?: number;
    dir?: number;
  }>;
}

export interface FullAnalysis {
  lat: number;
  lon: number;
  date: string;
  status: string;
  stations: Station[];
  timeseries: TimeseriesData;
  top_winds: TopWind[];
  heatmap_models: Record<string, Record<string, Array<Record<string, number>>>>;
  taf_verification: Array<Record<string, unknown>>;
}

async function apiFetch<T>(url: string, options?: RequestInit): Promise<T> {
  const resp = await fetch(`${BASE}${url}`, options);
  if (!resp.ok) {
    const text = await resp.text();
    throw new Error(`API ${resp.status}: ${text}`);
  }
  return resp.json();
}

export async function createAnalysis(req: AnalysisRequest): Promise<AnalysisResponse> {
  return apiFetch('/api/analysis', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(req),
  });
}

export async function getAnalysis(id: string): Promise<FullAnalysis> {
  return apiFetch(`/api/analysis/${id}`);
}

export async function getTimeseries(id: string, height: number): Promise<{
  analysis_id: string; height_m: number; timeseries: TimeseriesData;
}> {
  return apiFetch(`/api/timeseries/${id}?height=${height}`);
}

export async function getStations(id: string): Promise<Station[]> {
  return apiFetch(`/api/stations/${id}`);
}

export async function getTopWinds(id: string): Promise<TopWind[]> {
  return apiFetch(`/api/top-winds/${id}`);
}

export async function getHeatmapModels(id: string): Promise<Record<string, {
  n_frames: number; first_ts: string; last_ts: string; n_points: number;
}>> {
  return apiFetch(`/api/heatmap/${id}/models`);
}

export async function getHeatmapFrame(id: string, model: string, timestamp: string): Promise<HeatmapFrame> {
  return apiFetch(`/api/heatmap/${id}/frame?model=${model}&timestamp=${encodeURIComponent(timestamp)}`);
}

export async function getHeatmapTimestamps(id: string, model: string): Promise<string[]> {
  return apiFetch(`/api/heatmap/${id}/timestamps?model=${model}`);
}

export function exportUrl(id: string, fmt: 'csv' | 'xlsx' = 'csv'): string {
  return `${BASE}/api/export/${id}?fmt=${fmt}`;
}

// ── Statistics types ──

export interface WindRoseData {
  directions: string[];
  speed_bins: string[];
  frequencies: number[][];
  calm_pct: number;
}

export interface WeibullData {
  k: number | null;
  lambda_: number | null;
  mean_ms?: number;
  std_ms?: number;
  n_samples?: number;
  x: number[];
  pdf_weibull: number[];
  pdf_rayleigh: number[];
  cdf: number[];
  exceedance: number[];
  p50_ms: number;
  p90_ms: number;
  p95_ms: number;
  hist_counts: number[];
  hist_edges: number[];
  insufficient_data?: boolean;
}

export interface GustAnalysisData {
  scatter_sustained: number[];
  scatter_gust: number[];
  gf_times: string[];
  gf_values: number[];
  gf_stats: { mean: number; median: number; std: number; max: number; min: number };
  hist_counts: number[];
  hist_edges: number[];
  insufficient_data?: boolean;
}

export interface HeightProfileData {
  heights: number[];
  mean_ms: number[];
  mean_kmh: number[];
  p10_kmh: number[];
  p90_kmh: number[];
  insufficient_data?: boolean;
}

export interface SourceHeatmapData {
  hours: number[];
  sources: string[];
  matrix: (number | null)[][];
}

export interface SourceStatEntry {
  source: string;
  category: string;
  n_records: number;
  gust_mean: number;
  gust_median: number;
  gust_std: number;
  gust_min: number;
  gust_max: number;
  gust_p25: number;
  gust_p75: number;
  gust_p95: number;
  sust_mean?: number;
  sust_max?: number;
  prevailing_dir?: string;
  gust_factor?: number;
  turbulence_intensity?: number;
}

export interface ModelComparisonData {
  measured: Record<string, { times: string[]; gusts: (number | null)[]; sustained: (number | null)[]; dir: (number | null)[] }>;
  modeled: Record<string, { times: string[]; gusts: (number | null)[]; sustained: (number | null)[]; dir: (number | null)[] }>;
}

export interface MethodologyData {
  target_height_m: number;
  z0: number;
  height_factors: Record<string, number>;
  height_formula: string;
  sources: Array<{ name: string; records: number; status: string }>;
  n_stations: number;
  n_measured: number;
  n_modeled: number;
  limitations: string[];
}

export interface Statistics {
  weibull: WeibullData | null;
  gust_analysis: GustAnalysisData | null;
  height_profile: HeightProfileData | null;
  source_heatmap: SourceHeatmapData | null;
  source_statistics: SourceStatEntry[] | null;
  model_comparison: ModelComparisonData | null;
  wind_rose_ensemble: WindRoseData | null;
  wind_rose: Record<string, WindRoseData> | null;
}

export async function getStatistics(id: string): Promise<Statistics> {
  return apiFetch(`/api/stats/${id}`);
}

export async function getMethodology(id: string): Promise<MethodologyData> {
  return apiFetch(`/api/methodology/${id}`);
}
