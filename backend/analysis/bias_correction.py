"""IDW-based bias correction: obs/model ratio interpolation."""

from __future__ import annotations

import math
from typing import Optional

import numpy as np

from backend.analysis.helpers import haversine_km


def compute_station_bias_ratios(
    obs_stations: list[dict],
    model_values: dict[str, float],
    wind_field: str = "max_gust_kmh",
) -> list[dict]:
    """
    For each observation station, compute obs/model ratio.

    Parameters:
        obs_stations: list of dicts with 'id', 'lat', 'lon', and the wind_field key
        model_values: dict mapping station_id → model prediction at that station's grid cell

    Returns list of dicts with 'station_id', 'lat', 'lon', 'obs', 'model', 'ratio'.
    """
    ratios = []
    for st in obs_stations:
        obs_val = st.get(wind_field)
        model_val = model_values.get(st["id"])
        if obs_val and model_val and model_val > 0:
            ratios.append({
                "station_id": st["id"],
                "lat": st["lat"],
                "lon": st["lon"],
                "obs": obs_val,
                "model": model_val,
                "ratio": obs_val / model_val,
            })
    return ratios


def idw_interpolate(
    target_lat: float,
    target_lon: float,
    stations: list[dict],
    value_key: str = "ratio",
    power: float = 2.0,
    min_distance_km: float = 0.1,
) -> Optional[float]:
    """
    Inverse Distance Weighting interpolation.

    Parameters:
        target_lat, target_lon: point to interpolate to
        stations: list of dicts with 'lat', 'lon', and value_key
        power: IDW exponent (2 = standard)
        min_distance_km: clamp to avoid division by zero
    """
    if not stations:
        return None

    weights = []
    values = []
    for st in stations:
        val = st.get(value_key)
        if val is None:
            continue
        dist = haversine_km(target_lat, target_lon, st["lat"], st["lon"])
        dist = max(dist, min_distance_km)
        w = 1.0 / (dist ** power)
        weights.append(w)
        values.append(val)

    if not weights:
        return None

    total_w = sum(weights)
    return sum(w * v for w, v in zip(weights, values)) / total_w


def apply_bias_correction(
    raw_model_value: float,
    bias_ratio: float,
) -> float:
    """Apply a multiplicative bias correction factor."""
    return raw_model_value * bias_ratio
