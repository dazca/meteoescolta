"""Pure-math helpers — haversine, unit conversions, wind components."""

from __future__ import annotations

import math
from typing import Optional

import numpy as np


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two points in kilometres."""
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    )
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def ms_to_kmh(v: float) -> float:
    return v * 3.6


def kmh_to_ms(v: float) -> float:
    return v / 3.6


def kt_to_kmh(v: float) -> float:
    return v * 1.852


def kt_to_ms(v: float) -> float:
    return v * 0.514444


def wind_components_to_speed_dir(
    u: float | np.ndarray, v: float | np.ndarray
) -> tuple[float | np.ndarray, float | np.ndarray]:
    """Convert u,v wind components to (speed_ms, meteorological_direction_deg)."""
    speed = np.sqrt(u**2 + v**2)
    direction = (270 - np.degrees(np.arctan2(v, u))) % 360
    return speed, direction


def beaufort_scale(speed_ms: float) -> int:
    """Return Beaufort number for a given mean wind speed in m/s."""
    thresholds = [0.5, 1.6, 3.4, 5.5, 8.0, 10.8, 13.9, 17.2, 20.8, 24.5, 28.5, 32.7]
    for i, t in enumerate(thresholds):
        if speed_ms < t:
            return i
    return 12


def beaufort_label(speed_ms: float) -> str:
    labels = [
        "Calm", "Light air", "Light breeze", "Gentle breeze", "Moderate breeze",
        "Fresh breeze", "Strong breeze", "Near gale", "Gale", "Strong gale",
        "Storm", "Violent storm", "Hurricane force",
    ]
    return labels[beaufort_scale(speed_ms)]


def direction_label(deg: Optional[float]) -> str:
    """e.g. 315 → 'NW'."""
    if deg is None:
        return "—"
    dirs = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
            "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
    return dirs[round(deg / 22.5) % 16]


def sanitize_for_json(obj, ndigits: int = 2):
    """Recursively replace NaN/inf with None, round floats, convert numpy types."""
    if isinstance(obj, dict):
        return {k: sanitize_for_json(v, ndigits) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [sanitize_for_json(v, ndigits) for v in obj]
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return round(obj, ndigits)
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        v = float(obj)
        if math.isnan(v) or math.isinf(v):
            return None
        return round(v, ndigits)
    if isinstance(obj, np.ndarray):
        return sanitize_for_json(obj.tolist(), ndigits)
    return obj
