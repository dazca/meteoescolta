"""Logarithmic wind profile height correction."""

from __future__ import annotations

import math
from typing import Optional

import numpy as np
import pandas as pd


def log_wind_profile(
    v_ref: float,
    z_ref: float,
    z_target: float,
    z0: float = 0.1,
) -> float:
    """
    Logarithmic wind profile height correction.

        v(z_target) = v_ref × ln(z_target / z0) / ln(z_ref / z0)

    Parameters:
        v_ref:     wind speed at reference height (m/s or any unit)
        z_ref:     reference measurement height (m)
        z_target:  target height (m)
        z0:        surface roughness length (m), default 0.1 (suburban)
    
    Common z0 values:
        0.0002  water/sea
        0.005   open flat terrain (airports)
        0.03    open agricultural, few buildings
        0.1     suburban, scattered obstacles
        0.5     urban, dense obstacles
        1.0     city center, tall buildings
    """
    if z_ref <= z0 or z_target <= z0 or v_ref is None:
        return v_ref
    if pd.isna(v_ref):
        return float("nan")
    return v_ref * math.log(z_target / z0) / math.log(z_ref / z0)


def height_correction_factor(z_ref: float, z_target: float, z0: float = 0.1) -> float:
    """Return the multiplicative factor for converting from z_ref to z_target."""
    if z_ref <= z0 or z_target <= z0:
        return 1.0
    return math.log(z_target / z0) / math.log(z_ref / z0)


# Pre-computed factors for standard heights (z0=0.1m suburban)
FACTORS_SUBURBAN = {
    (10, 11): height_correction_factor(10, 11, 0.1),
    (10, 15): height_correction_factor(10, 15, 0.1),
    (10, 20): height_correction_factor(10, 20, 0.1),
    (100, 20): height_correction_factor(100, 20, 0.1),
    (80, 20): height_correction_factor(80, 20, 0.1),
    (2, 10): height_correction_factor(2, 10, 0.1),
    (2, 20): height_correction_factor(2, 20, 0.1),
}


def correct_series_height(
    series: pd.Series,
    z_ref: float,
    z_target: float,
    z0: float = 0.1,
) -> pd.Series:
    """Apply log-profile correction to an entire pandas Series."""
    factor = height_correction_factor(z_ref, z_target, z0)
    return series * factor


def correct_df_wind_columns(
    df: pd.DataFrame,
    z_ref: float,
    targets: list[float] | None = None,
    z0: float = 0.1,
    speed_col: str = "wind_speed_ms",
    gust_col: str = "wind_gust_ms",
) -> pd.DataFrame:
    """
    Add height-corrected columns to a DataFrame.
    
    For each target height h, adds columns:
        wind_speed_{h}m_ms, wind_gust_{h}m_ms
        wind_speed_{h}m_kmh, wind_gust_{h}m_kmh
    """
    if targets is None:
        targets = [11, 15, 20]

    df = df.copy()
    for h in targets:
        factor = height_correction_factor(z_ref, h, z0)
        h_int = int(h)
        if speed_col in df.columns:
            df[f"wind_speed_{h_int}m_ms"] = df[speed_col] * factor
            df[f"wind_speed_{h_int}m_kmh"] = df[speed_col] * factor * 3.6
        if gust_col in df.columns:
            df[f"wind_gust_{h_int}m_ms"] = df[gust_col] * factor
            df[f"wind_gust_{h_int}m_kmh"] = df[gust_col] * factor * 3.6

    return df


# ── Roughness length estimation ──

TERRAIN_Z0 = {
    "water": 0.0002,
    "sea": 0.0002,
    "airport": 0.005,
    "open_flat": 0.03,
    "agricultural": 0.03,
    "suburban": 0.1,
    "urban": 0.5,
    "city_center": 1.0,
}


def estimate_z0(terrain_type: str = "suburban") -> float:
    """Return z0 for a given terrain type string."""
    return TERRAIN_Z0.get(terrain_type.lower(), 0.1)
