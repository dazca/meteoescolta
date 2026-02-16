"""Station reliability scoring — 5-factor weighted quality assessment."""

from __future__ import annotations

from typing import Optional

import pandas as pd

from backend.analysis.helpers import haversine_km


def compute_reliability_score(
    station_info: dict,
    station_df: Optional[pd.DataFrame] = None,
    station_type: str = "XEMA",
    max_distance_km: float = 30.0,
) -> dict:
    """
    Compute a 0–100 reliability score for a station.

    Factors (weights):
        Distance        (30%)  — closer = better, linear decay 0→max_distance
        Sensor height   (20%)  — 10 m WMO standard = ideal
        Terrain exposure(20%)  — airport/open > suburban > valley
        Data completeness(15%) — % of expected hours with valid data
        Data freshness  (15%)  — temporal resolution quality

    Returns dict with 'total' and per-factor raw scores (0–100 each).
    """
    scores: dict[str, float] = {}

    # ── 1. Distance (30%) ──
    dist_km = station_info.get("distance_km", station_info.get("dist_km", max_distance_km))
    scores["distance"] = max(0.0, 100.0 * (1 - dist_km / max_distance_km)) * 0.30

    # ── 2. Sensor height (20%) ──
    anem_h = station_info.get("anem_height_m", station_info.get("anemometer_height_m", 10))
    if station_type == "METAR":
        anem_h = 10
    elif station_type == "Meteoclimatic":
        anem_h = 5  # citizen stations, typically rooftop ~5 m

    if anem_h == 10:
        scores["sensor_height"] = 100 * 0.20
    elif anem_h == 2:
        scores["sensor_height"] = 40 * 0.20
    elif 8 <= anem_h <= 12:
        scores["sensor_height"] = 85 * 0.20
    else:
        scores["sensor_height"] = max(20, 100 - abs(anem_h - 10) * 8) * 0.20

    # ── 3. Terrain exposure (20%) ──
    name = station_info.get("name", "").lower()
    elev_m = station_info.get("elevation_m", station_info.get("elev_m", 100))

    if station_type == "METAR":
        terrain_score = 95.0  # airport, WMO-compliant siting
    elif station_type == "Model":
        terrain_score = 70.0
    elif station_type == "Meteoclimatic":
        terrain_score = 40.0  # rooftop, non-standard
    else:
        terrain_score = 70.0  # default suburban
        if any(k in name for k in ("aeroport", "airport", "aeròdrom", "prat")):
            terrain_score = 90
        elif any(k in name for k in ("port", "bocana", "zal", "filipines")):
            terrain_score = 85
        elif any(k in name for k in ("fabra", "observatori", "rascler", "montserrat")):
            terrain_score = 80
        elif any(k in name for k in ("parc agrari", "zona universitària")):
            terrain_score = 75
        elif any(k in name for k in ("raval", "museu", "badalona")):
            terrain_score = 55
        elif elev_m is not None and elev_m > 400:
            terrain_score = 75
        elif elev_m is not None and elev_m < 20:
            terrain_score = 80
    scores["terrain"] = terrain_score * 0.20

    # ── 4. Data completeness (15%) ──
    if station_df is not None and len(station_df) > 0:
        expected_hours = 24
        wind_col = None
        for c in ("wind_speed_ms", "wind_speed_kmh", "wind_speed_10m_ms"):
            if c in station_df.columns:
                wind_col = c
                break
        if wind_col:
            valid_count = station_df[wind_col].notna().sum()
            completeness = min(100.0, valid_count / expected_hours * 100)
        else:
            completeness = 0.0
    elif station_type == "Model":
        completeness = 95.0
    else:
        completeness = 0.0
    scores["completeness"] = completeness * 0.15

    # ── 5. Data freshness / temporal resolution (15%) ──
    if station_df is not None and len(station_df) > 1:
        timestamps = pd.to_datetime(station_df["timestamp"]).sort_values()
        if len(timestamps) > 1:
            median_gap_min = timestamps.diff().dropna().median().total_seconds() / 60
            if median_gap_min <= 10:
                freshness = 100.0
            elif median_gap_min <= 30:
                freshness = 90.0
            elif median_gap_min <= 60:
                freshness = 75.0
            else:
                freshness = 50.0
        else:
            freshness = 30.0
    elif station_type == "Model":
        freshness = 70.0
    elif station_type == "Meteoclimatic":
        freshness = 20.0
    else:
        freshness = 0.0
    scores["freshness"] = freshness * 0.15

    total = sum(scores.values())
    return {
        "total": round(total, 1),
        "distance": round(scores["distance"] / 0.30, 0),
        "sensor_height": round(scores["sensor_height"] / 0.20, 0),
        "terrain": round(scores["terrain"] / 0.20, 0),
        "completeness": round(scores["completeness"] / 0.15, 0),
        "freshness": round(scores["freshness"] / 0.15, 0),
    }
