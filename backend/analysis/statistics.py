"""Wind statistics — Weibull, wind rose, gust factor, height profile, source matrix."""

from __future__ import annotations

import logging
import math
from typing import Any

import numpy as np
from scipy import stats as sp_stats

from backend.analysis.wind_profile import log_wind_profile

logger = logging.getLogger(__name__)

# ── 16 compass directions ──
DIRECTIONS_16 = [
    "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
    "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
]
DIR_EDGES = np.linspace(-11.25, 360 - 11.25, 17)  # bin edges


def _dir_sector(deg: float) -> int:
    """Map degree 0-360 to 0-15 sector index."""
    return int(((deg + 11.25) % 360) / 22.5)


# ═══════════════════════════════════════════════════════════════════════════
#  Wind Rose
# ═══════════════════════════════════════════════════════════════════════════

SPEED_BINS_MS = [0, 1, 2, 3, 5, 7, 10, 15, 25]
SPEED_LABELS = ["0-1", "1-2", "2-3", "3-5", "5-7", "7-10", "10-15", "15+"]


def compute_wind_rose(
    speeds_ms: list[float | None],
    directions: list[float | None],
) -> dict[str, Any]:
    """Compute wind rose data: frequency per direction × speed bin.

    Returns dict with:
        directions: list[str]  (16 compass labels)
        speed_bins: list[str]  (speed range labels)
        frequencies: list[list[float]]  (16 × n_bins, % of total)
        calm_pct: float  (% calm, speed < 0.5 m/s)
    """
    ws = np.array([s for s, d in zip(speeds_ms, directions)
                    if s is not None and d is not None and s >= 0], dtype=float)
    wd = np.array([d for s, d in zip(speeds_ms, directions)
                    if s is not None and d is not None and s >= 0], dtype=float)

    if len(ws) < 5:
        return {"directions": DIRECTIONS_16, "speed_bins": SPEED_LABELS,
                "frequencies": [[0.0] * len(SPEED_LABELS)] * 16, "calm_pct": 0.0}

    total = len(ws)
    calm = float(np.sum(ws < 0.5)) / total * 100

    freqs: list[list[float]] = []
    for s in range(16):
        sector_mask = np.array([_dir_sector(d) == s for d in wd])
        sector_ws = ws[sector_mask]
        row: list[float] = []
        for i in range(len(SPEED_BINS_MS) - 1):
            lo, hi = SPEED_BINS_MS[i], SPEED_BINS_MS[i + 1]
            count = np.sum((sector_ws >= lo) & (sector_ws < hi))
            row.append(float(count) / total * 100)
        # Last bin: >= last edge
        row.append(float(np.sum(sector_ws >= SPEED_BINS_MS[-1])) / total * 100)
        freqs.append(row)

    return {
        "directions": DIRECTIONS_16,
        "speed_bins": SPEED_LABELS,
        "frequencies": freqs,
        "calm_pct": round(calm, 1),
    }


# ═══════════════════════════════════════════════════════════════════════════
#  Weibull Distribution
# ═══════════════════════════════════════════════════════════════════════════

def compute_weibull(speeds_ms: list[float | None]) -> dict[str, Any]:
    """Fit Weibull + Rayleigh to positive wind speeds.

    Returns: k, lambda, pdf_x, pdf_weibull, pdf_rayleigh, cdf, exceedance,
             percentiles (P50, P90, P95).
    """
    ws = np.array([s for s in speeds_ms if s is not None and s > 0.1], dtype=float)
    if len(ws) < 10:
        return {"k": None, "lambda_": None, "insufficient_data": True}

    # Fit Weibull
    shape, loc, scale = sp_stats.weibull_min.fit(ws, floc=0)

    # Rayleigh
    rayleigh_scale = float(ws.mean()) * math.sqrt(2 / math.pi)

    x = np.linspace(0, float(ws.max()) * 1.3, 80)
    pdf_w = sp_stats.weibull_min.pdf(x, shape, loc=0, scale=scale)
    pdf_r = sp_stats.rayleigh.pdf(x, scale=rayleigh_scale)
    cdf_w = sp_stats.weibull_min.cdf(x, shape, loc=0, scale=scale)

    # Percentiles
    p50 = float(sp_stats.weibull_min.ppf(0.50, shape, loc=0, scale=scale))
    p90 = float(sp_stats.weibull_min.ppf(0.90, shape, loc=0, scale=scale))
    p95 = float(sp_stats.weibull_min.ppf(0.95, shape, loc=0, scale=scale))

    # Histogram bins for overlay
    hist_counts, hist_edges = np.histogram(ws, bins=20, density=True)

    return {
        "k": round(float(shape), 3),
        "lambda_": round(float(scale), 3),
        "mean_ms": round(float(ws.mean()), 2),
        "std_ms": round(float(ws.std()), 2),
        "n_samples": int(len(ws)),
        "x": [round(v, 2) for v in x.tolist()],
        "pdf_weibull": [round(v, 5) for v in pdf_w.tolist()],
        "pdf_rayleigh": [round(v, 5) for v in pdf_r.tolist()],
        "cdf": [round(v, 4) for v in cdf_w.tolist()],
        "exceedance": [round(1 - v, 4) for v in cdf_w.tolist()],
        "p50_ms": round(p50, 2),
        "p90_ms": round(p90, 2),
        "p95_ms": round(p95, 2),
        "hist_counts": [round(v, 5) for v in hist_counts.tolist()],
        "hist_edges": [round(v, 2) for v in hist_edges.tolist()],
    }


# ═══════════════════════════════════════════════════════════════════════════
#  Gust Factor Analysis
# ═══════════════════════════════════════════════════════════════════════════

def compute_gust_analysis(
    sustained_kmh: list[float | None],
    gust_kmh: list[float | None],
    times: list[str | None],
) -> dict[str, Any]:
    """Compute gust factor analysis: scatter, time series, histogram.

    Returns: scatter_sustained, scatter_gust, gf_times, gf_values,
             gf_histogram (bins + counts), gf_stats (mean, median, std, max).
    """
    pairs = [(s, g, t) for s, g, t in zip(sustained_kmh, gust_kmh, times)
             if s is not None and g is not None and s > 1]

    if len(pairs) < 5:
        return {"insufficient_data": True}

    sustained = np.array([p[0] for p in pairs])
    gusts = np.array([p[1] for p in pairs])
    ts = [p[2] for p in pairs]
    gf = gusts / sustained

    # Histogram
    hist_counts, hist_edges = np.histogram(gf, bins=20)

    return {
        "scatter_sustained": [round(v, 1) for v in sustained.tolist()],
        "scatter_gust": [round(v, 1) for v in gusts.tolist()],
        "gf_times": ts,
        "gf_values": [round(v, 3) for v in gf.tolist()],
        "gf_stats": {
            "mean": round(float(gf.mean()), 3),
            "median": round(float(np.median(gf)), 3),
            "std": round(float(gf.std()), 3),
            "max": round(float(gf.max()), 3),
            "min": round(float(gf.min()), 3),
        },
        "hist_counts": hist_counts.tolist(),
        "hist_edges": [round(v, 3) for v in hist_edges.tolist()],
    }


# ═══════════════════════════════════════════════════════════════════════════
#  Wind Profile (Height vs Speed)
# ═══════════════════════════════════════════════════════════════════════════

PROFILE_HEIGHTS = [2, 5, 10, 11, 15, 20, 30, 50, 80, 100]


def compute_height_profile(
    speeds_10m_ms: list[float | None],
    z0: float = 0.1,
) -> dict[str, Any]:
    """Compute wind speed at multiple heights using log profile.

    Returns: heights, mean_speeds_ms, mean_speeds_kmh,
             envelope_lo, envelope_hi (P10/P90 at each height).
    """
    ws10 = np.array([s for s in speeds_10m_ms if s is not None and s > 0], dtype=float)
    if len(ws10) < 3:
        return {"insufficient_data": True}

    result_mean: list[float] = []
    result_lo: list[float] = []
    result_hi: list[float] = []

    for h in PROFILE_HEIGHTS:
        corrected = np.array([log_wind_profile(v, 10, h, z0) for v in ws10])
        result_mean.append(round(float(corrected.mean()), 2))
        result_lo.append(round(float(np.percentile(corrected, 10)), 2))
        result_hi.append(round(float(np.percentile(corrected, 90)), 2))

    return {
        "heights": PROFILE_HEIGHTS,
        "mean_ms": result_mean,
        "mean_kmh": [round(v * 3.6, 1) for v in result_mean],
        "p10_kmh": [round(v * 3.6, 1) for v in result_lo],
        "p90_kmh": [round(v * 3.6, 1) for v in result_hi],
    }


# ═══════════════════════════════════════════════════════════════════════════
#  Source Heatmap (Hour × Source matrix)
# ═══════════════════════════════════════════════════════════════════════════

def compute_source_heatmap(
    timeseries: dict[str, dict],
    height: int = 11,
) -> dict[str, Any]:
    """Build hour × source matrix of mean values.

    Prefer gust at the requested height; fall back to other available series.

    Returns: hours (0-23), sources, matrix (sources × 24).
    """
    sources = sorted(timeseries.keys())
    hours = list(range(24))
    matrix: list[list[float | None]] = []

    preferred_keys = [
        f"g{height}",
        "g10", "g11", "g15", "g20",
        f"s{height}",
        "s10", "s11", "s15", "s20",
    ]

    for src in sources:
        ts = timeseries[src]
        times = ts.get("times", [])
        vals: list[float | None] = []
        for key in preferred_keys:
            candidate = ts.get(key, [])
            if isinstance(candidate, list) and any(v is not None for v in candidate):
                vals = candidate
                break
        # Bin by UTC hour
        hour_vals: dict[int, list[float]] = {h: [] for h in range(24)}
        for t, v in zip(times, vals):
            if t is None or v is None:
                continue
            try:
                h = int(str(t)[11:13]) if len(str(t)) >= 13 else -1
                if 0 <= h <= 23:
                    hour_vals[h].append(v)
            except (ValueError, IndexError):
                continue
        row = [round(np.mean(hour_vals[h]), 1) if hour_vals[h] else None for h in range(24)]
        matrix.append(row)

    return {"hours": hours, "sources": sources, "matrix": matrix}


# ═══════════════════════════════════════════════════════════════════════════
#  Comprehensive Per-Source Statistics
# ═══════════════════════════════════════════════════════════════════════════

SOURCE_CATEGORIES = {
    "METAR": "measured", "XEMA": "measured", "Meteoclimatic": "measured", "SYNOP": "measured",
    "Model": "modeled", "HiRes": "modeled",
}


def classify_source(source_name: str) -> str:
    """Classify a source name as 'measured' or 'modeled'."""
    if source_name.startswith("METAR_"):
        return "measured"
    if source_name.startswith("XEMA_"):
        return "measured"
    if source_name.startswith("SYNOP_") or source_name.startswith("Meteoclimatic"):
        return "measured"
    if any(source_name.startswith(p) for p in [
        "OpenMeteo_", "HiRes_", "meteofrance_", "dmi_", "icon_",
    ]):
        return "modeled"
    return "modeled"


def compute_source_statistics(
    timeseries: dict[str, dict],
    height: int = 11,
) -> list[dict[str, Any]]:
    """Compute per-source wind statistics.

    Returns list of dicts with: source, category (measured/modeled),
    n_records, mean, median, std, min, max, p25, p75, p95,
    prevailing_dir, turbulence_intensity, gust_factor.
    """
    gust_candidates = [f"g{height}", "g10", "g11", "g15", "g20"]
    sust_candidates = [f"s{height}", "s10", "s11", "s15", "s20"]
    results: list[dict[str, Any]] = []

    for src, ts in timeseries.items():
        gust_key_used = None
        sust_key_used = None

        gusts_raw: list[float | None] = []
        sustained_raw: list[float | None] = []

        for k in gust_candidates:
            vals = ts.get(k, [])
            if isinstance(vals, list) and any(v is not None for v in vals):
                gust_key_used = k
                gusts_raw = vals
                break
        for k in sust_candidates:
            vals = ts.get(k, [])
            if isinstance(vals, list) and any(v is not None for v in vals):
                sust_key_used = k
                sustained_raw = vals
                break

        gusts = [v for v in gusts_raw if v is not None]
        sustained = [v for v in sustained_raw if v is not None]
        dirs = [v for v in ts.get("dir", []) if v is not None]

        gust_proxy = False
        if not gusts and sustained:
            gusts = sustained
            gust_proxy = True

        if not gusts:
            continue

        g = np.array(gusts)
        s = np.array(sustained) if sustained else np.array([0.0])

        # Prevailing direction
        prevail_dir = None
        if dirs:
            sectors = [_dir_sector(d) for d in dirs]
            most_common = max(set(sectors), key=sectors.count)
            prevail_dir = DIRECTIONS_16[most_common]

        # Gust factor
        gf_mean = None
        if (not gust_proxy) and sustained and gusts and len(sustained_raw) == len(gusts_raw):
            gf_pairs = [(sv, gv) for sv, gv in zip(sustained_raw, gusts_raw) if sv is not None and gv is not None and sv > 1]
            gf_mean = float(np.mean([gv / sv for sv, gv in gf_pairs])) if gf_pairs else None

        entry: dict[str, Any] = {
            "source": src,
            "category": classify_source(src),
            "n_records": len(gusts),
            "gust_mean": round(float(g.mean()), 1),
            "gust_median": round(float(np.median(g)), 1),
            "gust_std": round(float(g.std()), 1),
            "gust_min": round(float(g.min()), 1),
            "gust_max": round(float(g.max()), 1),
            "gust_p25": round(float(np.percentile(g, 25)), 1),
            "gust_p75": round(float(np.percentile(g, 75)), 1),
            "gust_p95": round(float(np.percentile(g, 95)), 1),
        }

        if sustained:
            entry["sust_mean"] = round(float(s.mean()), 1)
            entry["sust_max"] = round(float(s.max()), 1)

        if gust_proxy:
            entry["gust_proxy"] = True
        if gust_key_used:
            entry["gust_key"] = gust_key_used
        if sust_key_used:
            entry["sust_key"] = sust_key_used

        if prevail_dir:
            entry["prevailing_dir"] = prevail_dir
        if gf_mean:
            entry["gust_factor"] = round(gf_mean, 2)

        # Turbulence intensity (std / mean of sustained wind)
        if sustained and float(s.mean()) > 0.5:
            entry["turbulence_intensity"] = round(float(s.std() / s.mean()), 3)

        results.append(entry)

    results.sort(key=lambda x: x.get("gust_max", 0), reverse=True)
    return results


# ═══════════════════════════════════════════════════════════════════════════
#  Model vs Measured Comparison
# ═══════════════════════════════════════════════════════════════════════════

def compute_model_comparison(
    timeseries: dict[str, dict],
    height: int = 11,
) -> dict[str, Any]:
    """Separate timeseries into measured vs modeled for overlay comparison.

    Returns: measured (dict of source→{times, gusts, sustained, dir}),
             modeled (same structure).
    """
    measured: dict[str, dict] = {}
    modeled: dict[str, dict] = {}

    gust_candidates = [f"g{height}", "g10", "g11", "g15", "g20"]
    sust_candidates = [f"s{height}", "s10", "s11", "s15", "s20"]

    for src, ts in timeseries.items():
        gusts = None
        sustained = None
        for k in gust_candidates:
            vals = ts.get(k)
            if isinstance(vals, list) and any(v is not None for v in vals):
                gusts = vals
                break
        for k in sust_candidates:
            vals = ts.get(k)
            if isinstance(vals, list) and any(v is not None for v in vals):
                sustained = vals
                break

        if gusts is None:
            gusts = ts.get(f"g{height}", ts.get("g10", []))
        if sustained is None:
            sustained = ts.get(f"s{height}", ts.get("s10", []))

        entry = {
            "times": ts.get("times", []),
            "gusts": gusts,
            "sustained": sustained,
            "dir": ts.get("dir", []),
        }
        cat = classify_source(src)
        if cat == "measured":
            measured[src] = entry
        else:
            modeled[src] = entry

    return {"measured": measured, "modeled": modeled}


# ═══════════════════════════════════════════════════════════════════════════
#  Methodology info builder
# ═══════════════════════════════════════════════════════════════════════════

def build_methodology(
    sources: dict[str, int],
    stations: list[dict],
    target_height_m: float,
    z0: float,
) -> dict[str, Any]:
    """Build methodology section content."""
    # Height correction factors
    factors = {}
    for h in [10, 11, 15, 20, 50, 80, 100]:
        factors[f"{h}m"] = round(log_wind_profile(1.0, 10, h, z0), 4)

    # Source summary
    source_list = []
    for name, count in sources.items():
        source_list.append({
            "name": name,
            "records": count,
            "status": "active" if count > 0 else "no_data",
        })

    # Auto-detect limitations
    limitations = []
    for name, count in sources.items():
        if count == 0:
            limitations.append(f"{name}: returned 0 records")

    return {
        "target_height_m": target_height_m,
        "z0": z0,
        "height_factors": factors,
        "height_formula": "v(z) = v(z_ref) × ln(z/z₀) / ln(z_ref/z₀)",
        "sources": source_list,
        "n_stations": len(stations),
        "n_measured": len([s for s in stations if s.get("type") in ("METAR", "XEMA", "Meteoclimatic", "SYNOP")]),
        "n_modeled": len([s for s in stations if s.get("type") in ("Model", "HiRes")]),
        "limitations": limitations,
    }
