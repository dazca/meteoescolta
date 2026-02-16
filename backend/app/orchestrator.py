"""Analysis orchestrator — runs all fetchers and analysis for a single request."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any

from backend.analysis.bias_correction import apply_bias_correction, compute_station_bias_ratios
from backend.analysis.helpers import haversine_km
from backend.analysis.reliability import compute_reliability_score
from backend.analysis.statistics import (
    build_methodology,
    classify_source,
    compute_gust_analysis,
    compute_height_profile,
    compute_model_comparison,
    compute_source_heatmap,
    compute_source_statistics,
    compute_weibull,
    compute_wind_rose,
)
from backend.analysis.taf_verify import compute_taf_verification, parse_taf_wind_groups
from backend.analysis.wind_profile import log_wind_profile
from backend.app.config import settings
from backend.app.models import AnalysisStatus, SourceType
from backend.fetchers.metar import MetarIowaFetcher, TafFetcher, discover_airports
from backend.fetchers.meteoclimatic import MeteoclimaticFetcher
from backend.fetchers.ogimet import OgimetSynopFetcher
from backend.fetchers.open_meteo import (
    OpenMeteoArchiveFetcher,
    OpenMeteoForecastFetcher,
    OpenMeteoGridFetcher,
    OpenMeteoHiResFetcher,
)
from backend.fetchers.xema import XemaFetcher, get_nearby_stations

logger = logging.getLogger(__name__)


async def run_analysis(
    lat: float,
    lon: float,
    date: str,
    target_height_m: float | None = None,
    include_grid: bool = True,
    region: str = "ESCAT08",
) -> dict[str, Any]:
    """Run full wind analysis pipeline. Returns a dict ready for JSON response."""

    target_h = target_height_m or settings.target_height_m
    z0 = settings.surface_roughness_z0

    result: dict[str, Any] = {
        "lat": lat, "lon": lon, "date": date,
        "target_height_m": target_h,
        "status": AnalysisStatus.RUNNING.value,
        "sources": {},
        "stations": [],
        "timeseries": {},
        "heatmap_models": {},
        "top_winds": [],
        "taf_verification": [],
        "bias_correction": {},
    }

    # ── Phase 1: Fetch all sources concurrently ─────────────────────────────
    airports = discover_airports(lat, lon)

    fetchers = {
        "archive": OpenMeteoArchiveFetcher(lat, lon, date),
        "forecast": OpenMeteoForecastFetcher(lat, lon, date),
        "hires": OpenMeteoHiResFetcher(lat, lon, date),
        "metar": MetarIowaFetcher(lat, lon, date, airports=airports),
        "xema": XemaFetcher(lat, lon, date),
        "meteoclimatic": MeteoclimaticFetcher(lat, lon, date, region=region),
        "synop": OgimetSynopFetcher(lat, lon, date),
        "taf": TafFetcher(lat, lon, date, airports=airports),
    }

    raw_results: dict[str, Any] = {}
    parsed_results: dict[str, list] = {}

    # Run point-data fetchers concurrently
    async def _run_fetcher(name: str):
        try:
            f = fetchers[name]
            raw = await f.fetch_raw()
            parsed = f.parse(raw)
            raw_results[name] = raw
            parsed_results[name] = parsed
            logger.info(f"[orchestrator] {name}: {len(parsed)} records")
        except Exception as e:
            logger.error(f"[orchestrator] {name} failed: {e}")
            parsed_results[name] = []

    await asyncio.gather(
        *[_run_fetcher(n) for n in fetchers if n != "grid"]
    )

    # ── Phase 2: Spatial grid (optional, heavy) ─────────────────────────────
    if include_grid:
        try:
            grid_fetcher = OpenMeteoGridFetcher(lat, lon, date)
            grid_raw = await grid_fetcher.fetch_raw()
            grid_parsed = grid_fetcher.parse(grid_raw)
            parsed_results["grid"] = grid_parsed
            logger.info(f"[orchestrator] grid: {len(grid_parsed)} points")
        except Exception as e:
            logger.error(f"[orchestrator] grid failed: {e}")
            parsed_results["grid"] = []

    # ── Phase 3: Build station catalog ──────────────────────────────────────
    stations: list[dict] = []

    # METAR airports
    for ap in airports:
        has_data = any(
            r.get("source", "").endswith(ap["icao"])
            for r in parsed_results.get("metar", [])
        )
        station_info = {
            "name": ap["name"],
            "distance_km": ap["distance_km"],
            "anem_height_m": 10.0,
        }
        reliability = compute_reliability_score(station_info, station_type="METAR")
        stations.append({
            "name": ap["name"], "type": "METAR",
            "lat": ap["lat"], "lon": ap["lon"],
            "dist_km": ap["distance_km"],
            "has_data": has_data,
            "reliability": reliability["total"],
        })

    # XEMA
    for code, info in get_nearby_stations(lat, lon):
        has_data = any(
            r.get("station_code") == code for r in parsed_results.get("xema", [])
        )
        station_info = {
            "name": info["name"],
            "distance_km": info["distance_km"],
            "anem_height_m": info.get("anem_height_m", 10),
            "elev_m": info.get("elev_m"),
        }
        reliability = compute_reliability_score(station_info, station_type="XEMA")
        stations.append({
            "name": info["name"], "type": "XEMA",
            "lat": info["lat"], "lon": info["lon"],
            "elev_m": info.get("elev_m"),
            "dist_km": info["distance_km"],
            "has_data": has_data,
            "reliability": reliability["total"],
        })

    # Meteoclimatic (real-time snapshot)
    for mc in parsed_results.get("meteoclimatic", []):
        if mc.get("lat") and mc.get("lon"):
            stations.append({
                "name": mc["name"], "type": "Meteoclimatic",
                "lat": mc["lat"], "lon": mc["lon"],
                "dist_km": mc.get("dist_km"),
                "has_data": mc.get("has_wind", False),
            })

    result["stations"] = stations

    # ── Phase 4: Build time series ──────────────────────────────────────────
    timeseries: dict[str, dict] = {}

    for src_name, rows in [
        ("archive", parsed_results.get("archive", [])),
        ("forecast", parsed_results.get("forecast", [])),
        ("hires", parsed_results.get("hires", [])),
    ]:
        for row in rows:
            source = row.get("source", src_name)
            if source not in timeseries:
                timeseries[source] = {"times": [], "s10": [], "g10": [], "dir": [],
                                       "s11": [], "s15": [], "s20": [],
                                       "g11": [], "g15": [], "g20": []}
            ts = timeseries[source]
            ts["times"].append(row.get("timestamp"))

            ws10 = row.get("wind_speed_10m_ms")
            wg10 = row.get("wind_gust_10m_ms")

            ts["s10"].append(round(ws10 * 3.6, 1) if ws10 else None)
            ts["g10"].append(round(wg10 * 3.6, 1) if wg10 else None)
            ts["dir"].append(row.get("wind_dir_10m_deg"))

            for h in [11, 15, 20]:
                ws_h = log_wind_profile(ws10, 10, h, z0) if ws10 else None
                wg_h = log_wind_profile(wg10, 10, h, z0) if wg10 else None
                ts[f"s{h}"].append(round(ws_h * 3.6, 1) if ws_h else None)
                ts[f"g{h}"].append(round(wg_h * 3.6, 1) if wg_h else None)

    # METAR timeseries
    for row in parsed_results.get("metar", []):
        source = row.get("source", "METAR")
        if source not in timeseries:
            timeseries[source] = {"times": [], "s10": [], "g10": [], "dir": [],
                                   "s11": [], "s15": [], "s20": [],
                                   "g11": [], "g15": [], "g20": []}
        ts = timeseries[source]
        ts["times"].append(row.get("timestamp"))
        ts["s10"].append(row.get("wind_speed_kmh"))
        ts["g10"].append(row.get("wind_gust_kmh"))
        ts["dir"].append(row.get("wind_dir_deg"))
        for h in [11, 15, 20]:
            ws = row.get("wind_speed_ms")
            wg = row.get("wind_gust_ms")
            ws_h = log_wind_profile(ws, 10, h, z0) if ws else None
            wg_h = log_wind_profile(wg, 10, h, z0) if wg else None
            ts[f"s{h}"].append(round(ws_h * 3.6, 1) if ws_h else None)
            ts[f"g{h}"].append(round(wg_h * 3.6, 1) if wg_h else None)

    # XEMA timeseries
    for row in parsed_results.get("xema", []):
        source = row.get("source", "XEMA")
        if source not in timeseries:
            timeseries[source] = {"times": [], "s10": [], "g10": [], "dir": [],
                                   "s11": [], "s15": [], "s20": [],
                                   "g11": [], "g15": [], "g20": []}
        ts = timeseries[source]
        ts["times"].append(row.get("timestamp"))
        ts["s10"].append(row.get("wind_speed_kmh"))
        ts["g10"].append(row.get("wind_gust_kmh"))
        ts["dir"].append(row.get("wind_dir_deg"))
        for h in [11, 15, 20]:
            ws = row.get("wind_speed_ms")
            wg = row.get("wind_gust_ms")
            ws_h = log_wind_profile(ws, 10, h, z0) if ws else None
            wg_h = log_wind_profile(wg, 10, h, z0) if wg else None
            ts[f"s{h}"].append(round(ws_h * 3.6, 1) if ws_h else None)
            ts[f"g{h}"].append(round(wg_h * 3.6, 1) if wg_h else None)

    result["timeseries"] = timeseries

    # ── Phase 5: Top winds summary ──────────────────────────────────────────
    top_winds: list[dict] = []
    for src_key, ts_data in timeseries.items():
        entry: dict[str, Any] = {"source": src_key}
        for h in [10, 11, 15, 20]:
            sk = f"s{h}"
            gk = f"g{h}"
            vals_s = [v for v in ts_data.get(sk, []) if v is not None]
            vals_g = [v for v in ts_data.get(gk, []) if v is not None]
            if vals_s:
                entry[f"max_s{h}"] = max(vals_s)
            if vals_g:
                entry[f"max_g{h}"] = max(vals_g)
        top_winds.append(entry)
    top_winds.sort(key=lambda x: x.get("max_g20", 0), reverse=True)
    result["top_winds"] = top_winds

    # ── Phase 6: TAF verification ───────────────────────────────────────────
    for taf_entry in parsed_results.get("taf", []):
        icao = taf_entry.get("icao")
        taf_text = taf_entry.get("taf_text", "")
        metar_rows = [r for r in parsed_results.get("metar", []) if r.get("source", "").endswith(icao)]
        if taf_text and metar_rows:
            groups = parse_taf_wind_groups(taf_text, date)
            max_metar_gust = max(
                (r.get("wind_gust_kmh") or 0 for r in metar_rows), default=0
            )
            max_taf_gust = max((g.get("wind_gust_kt", 0) * 1.852 for g in groups), default=0)
            result["taf_verification"].append({
                "icao": icao,
                "n_groups": len(groups),
                "max_taf_gust_kmh": round(max_taf_gust, 1),
                "max_metar_gust_kmh": round(max_metar_gust, 1),
                "bias_kmh": round(max_taf_gust - max_metar_gust, 1),
            })

    # ── Phase 7: Build heatmap data ─────────────────────────────────────────
    grid_rows = parsed_results.get("grid", [])
    if grid_rows:
        # Group by model → timestamp → list of points
        heatmap_models: dict[str, dict[str, list]] = {}
        for row in grid_rows:
            model = row.get("model", "unknown")
            ts_str = row.get("timestamp", "")
            if model not in heatmap_models:
                heatmap_models[model] = {}
            if ts_str not in heatmap_models[model]:
                heatmap_models[model][ts_str] = []
            ws10 = row.get("wind_speed_10m_ms")
            wg10 = row.get("wind_gust_10m_ms")
            point = {
                "lat": row.get("lat"),
                "lon": row.get("lon"),
                "g10": round(wg10 * 3.6, 1) if wg10 else None,
                "s10": round(ws10 * 3.6, 1) if ws10 else None,
                "dir": row.get("wind_dir_10m_deg"),
            }
            # Add corrected heights
            for h in [11, 15, 20]:
                if wg10:
                    point[f"g{h}"] = round(log_wind_profile(wg10, 10, h, z0) * 3.6, 1)
                if ws10:
                    point[f"s{h}"] = round(log_wind_profile(ws10, 10, h, z0) * 3.6, 1)
            heatmap_models[model][ts_str].append(point)
        result["heatmap_models"] = heatmap_models

    # ── Phase 8: Compute statistics ─────────────────────────────────────────
    # Collect all wind speeds/gusts/dirs for ensemble stats
    all_speeds_ms: list[float | None] = []
    all_gusts_ms: list[float | None] = []
    all_speeds_10m_ms: list[float | None] = []
    all_gusts_kmh: list[float | None] = []
    all_sustained_kmh: list[float | None] = []
    all_dirs: list[float | None] = []
    all_times: list[str | None] = []

    for src, ts_data in timeseries.items():
        s_vals = ts_data.get(f"s{int(target_h)}", ts_data.get("s10", []))
        s10_vals = ts_data.get("s10", [])
        g_vals = ts_data.get(f"g{int(target_h)}", ts_data.get("g10", []))
        d_vals = ts_data.get("dir", [])
        t_vals = ts_data.get("times", [])

        # Convert km/h to m/s for Wind Rose + Weibull/profile
        # Wind Rose should represent gusts (per user requirement), while Weibull remains sustained.
        for g in g_vals:
            all_gusts_ms.append(g / 3.6 if g is not None else None)
        for s in s_vals:
            all_speeds_ms.append(s / 3.6 if s is not None else None)

        # Height profile must be based on 10m reference speeds.
        if isinstance(s10_vals, list) and any(v is not None for v in s10_vals):
            for s10 in s10_vals:
                all_speeds_10m_ms.append(s10 / 3.6 if s10 is not None else None)
        else:
            # Fallback: infer 10m from target height using the same log profile.
            for s in s_vals:
                if s is None:
                    all_speeds_10m_ms.append(None)
                else:
                    v_ms = s / 3.6
                    all_speeds_10m_ms.append(log_wind_profile(v_ms, float(target_h), 10.0, z0))
        all_gusts_kmh.extend(g_vals)
        all_sustained_kmh.extend(s_vals)
        all_dirs.extend(d_vals + [None] * (len(s_vals) - len(d_vals)))
        all_times.extend(t_vals + [None] * (len(s_vals) - len(t_vals)))

    # Per-source wind roses (top sources by record count) — gusts
    wind_roses: dict[str, dict] = {}
    src_by_count = sorted(timeseries.keys(), key=lambda k: len(timeseries[k].get("times", [])), reverse=True)
    for src in src_by_count[:8]:
        ts_data = timeseries[src]
        gusts = ts_data.get(f"g{int(target_h)}", ts_data.get("g10", []))
        gusts_ms = [v / 3.6 if v is not None else None for v in gusts]
        dirs = ts_data.get("dir", [])
        if any(d is not None for d in dirs):
            wind_roses[src] = compute_wind_rose(gusts_ms, dirs)

    result["wind_rose"] = wind_roses
    result["wind_rose_ensemble"] = compute_wind_rose(all_gusts_ms, all_dirs)
    result["weibull"] = compute_weibull(all_speeds_ms)
    result["gust_analysis"] = compute_gust_analysis(all_sustained_kmh, all_gusts_kmh, all_times)
    result["height_profile"] = compute_height_profile(all_speeds_10m_ms, z0)
    result["source_heatmap"] = compute_source_heatmap(timeseries, int(target_h))
    result["source_statistics"] = compute_source_statistics(timeseries, int(target_h))
    result["model_comparison"] = compute_model_comparison(timeseries, int(target_h))
    result["methodology"] = build_methodology(
        {name: len(rows) for name, rows in parsed_results.items()},
        stations, target_h, z0,
    )

    result["status"] = AnalysisStatus.COMPLETED.value
    result["sources"] = {name: len(rows) for name, rows in parsed_results.items()}

    # Cleanup fetcher HTTP clients
    for f in fetchers.values():
        await f.close()

    return result
