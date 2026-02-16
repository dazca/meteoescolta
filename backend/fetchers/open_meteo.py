"""Open-Meteo fetcher — archive, forecast, hi-res models, spatial grid."""

from __future__ import annotations

import asyncio
import itertools
import logging
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

from backend.analysis.wind_profile import log_wind_profile, height_correction_factor
from backend.app.config import settings
from backend.fetchers.base import BaseFetcher

logger = logging.getLogger(__name__)

# ── API endpoints ──
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
HIST_FORECAST_URL = "https://historical-forecast-api.open-meteo.com/v1/forecast"

# ── Standard hourly variables ──
ARCHIVE_HOURLY = ",".join([
    "wind_speed_10m", "wind_speed_100m",
    "wind_direction_10m", "wind_direction_100m",
    "wind_gusts_10m",
    "temperature_2m", "pressure_msl", "surface_pressure",
    "relative_humidity_2m",
])

FORECAST_HOURLY = ",".join([
    "wind_speed_10m", "wind_speed_80m", "wind_speed_120m", "wind_speed_180m",
    "wind_direction_10m", "wind_direction_80m", "wind_direction_120m", "wind_direction_180m",
    "wind_gusts_10m",
    "temperature_2m", "pressure_msl", "surface_pressure",
])

# ── Hi-res model definitions ──
HIRES_MODELS = {
    "icon_d2": {
        "label": "DWD ICON-D2 (~2 km)",
        "hourly": "wind_speed_10m,wind_speed_80m,wind_speed_120m,wind_direction_10m,wind_direction_80m,wind_direction_120m,wind_gusts_10m",
        "has_native_20m": False,
    },
    "meteofrance_arome_france_hd": {
        "label": "MF AROME France HD (~1.5 km)",
        "hourly": "wind_speed_10m,wind_speed_20m,wind_speed_50m,wind_speed_100m,wind_direction_10m,wind_direction_20m,wind_direction_50m,wind_direction_100m,wind_gusts_10m",
        "has_native_20m": True,
    },
    "dmi_harmonie_arome_europe": {
        "label": "DMI HARMONIE DINI (~2 km)",
        "hourly": "wind_speed_10m,wind_speed_80m,wind_speed_120m,wind_direction_10m,wind_direction_80m,wind_direction_120m,wind_gusts_10m",
        "has_native_20m": False,
    },
}

# ── Spatial grid model definitions ──
HEATMAP_MODELS = {
    "arome_hd": {
        "api_model": "meteofrance_arome_france_hd",
        "label": "AROME HD (1.5km)",
        "hourly": "wind_speed_10m,wind_speed_20m,wind_direction_10m,wind_direction_20m,wind_gusts_10m",
        "has_native_20m": True,
    },
    "icon_d2": {
        "api_model": "icon_d2",
        "label": "ICON-D2 (2km)",
        "hourly": "wind_speed_10m,wind_direction_10m,wind_gusts_10m",
        "has_native_20m": False,
    },
    "icon_eu": {
        "api_model": "icon_eu",
        "label": "ICON-EU (7km)",
        "hourly": "wind_speed_10m,wind_direction_10m,wind_gusts_10m",
        "has_native_20m": False,
    },
    "gfs": {
        "api_model": "gfs_seamless",
        "label": "GFS (25km)",
        "hourly": "wind_speed_10m,wind_direction_10m,wind_gusts_10m",
        "has_native_20m": False,
    },
    "harmonie": {
        "api_model": "dmi_harmonie_arome_europe",
        "label": "HARMONIE (2km)",
        "hourly": "wind_speed_10m,wind_direction_10m,wind_gusts_10m",
        "has_native_20m": False,
    },
    "ukv": {
        "api_model": "ukmo_uk_deterministic_2km",
        "label": "UKV (2km)",
        "hourly": "wind_speed_10m,wind_direction_10m,wind_gusts_10m",
        "has_native_20m": False,
    },
}


class OpenMeteoArchiveFetcher(BaseFetcher):
    """Fetch historical data from Open-Meteo Archive API (ERA5, IFS, etc.)."""

    name = "open_meteo_archive"
    ttl_hours = 168  # archive data doesn't change — cache for 1 week

    def __init__(self, lat: float, lon: float, date: str, models: list[str] | None = None, **kwargs):
        super().__init__(lat, lon, date, **kwargs)
        self.models = models or ["best_match", "ecmwf_ifs", "era5", "era5_land"]

    async def fetch_raw(self) -> dict[str, dict]:
        results = {}
        for model in self.models:
            params = {
                "latitude": self.lat,
                "longitude": self.lon,
                "start_date": self.date,
                "end_date": self.date,
                "hourly": ARCHIVE_HOURLY,
                "wind_speed_unit": "ms",
                "timezone": settings.timezone,
            }
            if model != "best_match":
                params["models"] = model

            cache_key = self._make_cache_key("archive", model, self.date, str(self.lat), str(self.lon))
            try:
                data = await self._cached_get(ARCHIVE_URL, params=params, cache_key=cache_key, ttl=self.ttl_hours)
                if isinstance(data, dict) and "hourly" in data:
                    results[model] = data
                    logger.info(f"[archive] {model}: {len(data['hourly'].get('time', []))} hours")
            except Exception as e:
                logger.warning(f"[archive] {model} failed: {e}")
        return results

    def parse(self, raw_data: dict[str, dict]) -> list[dict]:
        all_rows = []
        for model, data in raw_data.items():
            hourly = data.get("hourly", {})
            times = hourly.get("time", [])
            for i, t in enumerate(times):
                row = {
                    "source": f"OpenMeteo_{model}",
                    "timestamp": t,
                    "wind_speed_10m_ms": hourly.get("wind_speed_10m", [None] * len(times))[i],
                    "wind_speed_100m_ms": hourly.get("wind_speed_100m", [None] * len(times))[i],
                    "wind_dir_10m_deg": hourly.get("wind_direction_10m", [None] * len(times))[i],
                    "wind_dir_100m_deg": hourly.get("wind_direction_100m", [None] * len(times))[i],
                    "wind_gust_10m_ms": hourly.get("wind_gusts_10m", [None] * len(times))[i],
                    "temperature_2m_C": hourly.get("temperature_2m", [None] * len(times))[i],
                    "pressure_msl_hPa": hourly.get("pressure_msl", [None] * len(times))[i],
                    "grid_lat": data.get("latitude"),
                    "grid_lon": data.get("longitude"),
                    "grid_elevation": data.get("elevation"),
                }
                all_rows.append(row)
        return all_rows


class OpenMeteoForecastFetcher(BaseFetcher):
    """Fetch recent forecast data using past_days parameter."""

    name = "open_meteo_forecast"
    ttl_hours = 6  # forecast data updates frequently

    async def fetch_raw(self) -> dict | None:
        target = datetime.strptime(self.date, "%Y-%m-%d").date()
        today = datetime.now().date()
        days_ago = (today - target).days

        if days_ago > 16:
            logger.info(f"[forecast] Date {self.date} is {days_ago} days ago (max 16)")
            return None

        params = {
            "latitude": self.lat,
            "longitude": self.lon,
            "hourly": FORECAST_HOURLY,
            "wind_speed_unit": "ms",
            "timezone": settings.timezone,
            "past_days": days_ago,
            "forecast_days": 0,
        }
        cache_key = self._make_cache_key("forecast", self.date, str(self.lat), str(self.lon))
        data = await self._cached_get(FORECAST_URL, params=params, cache_key=cache_key, ttl=self.ttl_hours)
        return data if isinstance(data, dict) else None

    def parse(self, raw_data: dict | None) -> list[dict]:
        if not raw_data or "hourly" not in raw_data:
            return []
        hourly = raw_data["hourly"]
        times = hourly.get("time", [])
        target_prefix = self.date  # "YYYY-MM-DD"

        rows = []
        for i, t in enumerate(times):
            if not t.startswith(target_prefix):
                continue
            row = {
                "source": "OpenMeteo_Forecast",
                "timestamp": t,
                "wind_speed_10m_ms": hourly.get("wind_speed_10m", [None] * len(times))[i],
                "wind_speed_80m_ms": hourly.get("wind_speed_80m", [None] * len(times))[i],
                "wind_speed_120m_ms": hourly.get("wind_speed_120m", [None] * len(times))[i],
                "wind_speed_180m_ms": hourly.get("wind_speed_180m", [None] * len(times))[i],
                "wind_dir_10m_deg": hourly.get("wind_direction_10m", [None] * len(times))[i],
                "wind_gust_10m_ms": hourly.get("wind_gusts_10m", [None] * len(times))[i],
            }
            rows.append(row)
        return rows


class OpenMeteoHiResFetcher(BaseFetcher):
    """Fetch hi-res model data (AROME, HARMONIE, ICON-D2) from Historical Forecast API."""

    name = "open_meteo_hires"
    ttl_hours = 168

    def __init__(self, lat: float, lon: float, date: str, models: dict | None = None, **kwargs):
        super().__init__(lat, lon, date, **kwargs)
        self.models = models or HIRES_MODELS

    async def fetch_raw(self) -> dict[str, dict]:
        results = {}
        for model_key, model_info in self.models.items():
            params = {
                "latitude": self.lat,
                "longitude": self.lon,
                "start_date": self.date,
                "end_date": self.date,
                "hourly": model_info["hourly"],
                "models": model_key,
                "wind_speed_unit": "ms",
                "timezone": "UTC",
            }
            cache_key = self._make_cache_key("hires", model_key, self.date, str(self.lat), str(self.lon))
            try:
                data = await self._cached_get(HIST_FORECAST_URL, params=params, cache_key=cache_key, ttl=self.ttl_hours)
                if isinstance(data, dict) and "hourly" in data:
                    results[model_key] = {"data": data, "info": model_info}
                    n = len(data["hourly"].get("time", []))
                    logger.info(f"[hires] {model_info['label']}: {n} hours")
            except Exception as e:
                logger.warning(f"[hires] {model_key} failed: {e}")
        return results

    def parse(self, raw_data: dict[str, dict]) -> list[dict]:
        rows = []
        z0 = settings.surface_roughness_z0
        for model_key, entry in raw_data.items():
            data = entry["data"]
            info = entry["info"]
            hourly = data.get("hourly", {})
            times = hourly.get("time", [])

            for i, t in enumerate(times):
                ws10 = hourly.get("wind_speed_10m", [None] * len(times))[i]
                wg10 = hourly.get("wind_gusts_10m", [None] * len(times))[i]
                wd10 = hourly.get("wind_direction_10m", [None] * len(times))[i]
                ws20 = hourly.get("wind_speed_20m", [None] * len(times))[i]

                # Compute 20m if not native
                if ws20 is None and ws10 is not None:
                    ws20 = log_wind_profile(ws10, 10, 20, z0)
                wg20 = log_wind_profile(wg10, 10, 20, z0) if wg10 is not None else None

                row = {
                    "source": f"HiRes_{model_key}",
                    "timestamp": t,
                    "wind_speed_10m_ms": ws10,
                    "wind_gust_10m_ms": wg10,
                    "wind_dir_10m_deg": wd10,
                    "wind_speed_20m_ms": ws20,
                    "wind_gust_20m_ms": wg20,
                    "grid_lat": data.get("latitude"),
                    "grid_lon": data.get("longitude"),
                    "grid_elevation": data.get("elevation"),
                }
                # Add any extra heights
                for h in [50, 80, 100, 120]:
                    key = f"wind_speed_{h}m"
                    vals = hourly.get(key, [None] * len(times))
                    if i < len(vals) and vals[i] is not None:
                        row[f"wind_speed_{h}m_ms"] = vals[i]

                rows.append(row)
        return rows


class OpenMeteoGridFetcher(BaseFetcher):
    """Fetch spatial grid data for heatmap rendering — multiple models × ~170 grid points."""

    name = "open_meteo_grid"
    ttl_hours = 168

    def __init__(self, lat: float, lon: float, date: str, models: dict | None = None, **kwargs):
        super().__init__(lat, lon, date, **kwargs)
        self.models = models or HEATMAP_MODELS

        # Build grid
        lat_min = lat - settings.grid_lat_pad
        lat_max = lat + settings.grid_lat_pad
        lon_min = lon - settings.grid_lon_pad
        lon_max = lon + settings.grid_lon_pad
        step = settings.grid_step_deg

        grid_lats = np.arange(lat_min, lat_max + step / 2, step)
        grid_lons = np.arange(lon_min, lon_max + step / 2, step)
        self.grid_points = list(itertools.product(grid_lats, grid_lons))
        logger.info(f"[grid] {len(grid_lats)} lats × {len(grid_lons)} lons = {len(self.grid_points)} points")

    async def fetch_raw(self) -> dict[str, dict]:
        """Returns {model_key: {(lat,lon): raw_api_response}}."""
        results = {}
        for model_key, model_info in self.models.items():
            logger.info(f"[grid] Fetching {model_info['label']}...")
            grid_data: dict[tuple, dict] = {}
            fail_count = 0

            for i, (glat, glon) in enumerate(self.grid_points):
                params = {
                    "latitude": round(float(glat), 4),
                    "longitude": round(float(glon), 4),
                    "start_date": self.date,
                    "end_date": self.date,
                    "hourly": model_info["hourly"],
                    "models": model_info["api_model"],
                    "wind_speed_unit": "ms",
                    "timezone": "UTC",
                }
                cache_key = self._make_cache_key(
                    "grid", model_key, self.date, f"{glat:.4f}", f"{glon:.4f}"
                )
                try:
                    data = await self._cached_get(
                        HIST_FORECAST_URL, params=params, cache_key=cache_key, ttl=self.ttl_hours,
                    )
                    if isinstance(data, dict) and "hourly" in data:
                        actual_lat = data.get("latitude", float(glat))
                        actual_lon = data.get("longitude", float(glon))
                        key = (round(actual_lat, 4), round(actual_lon, 4))
                        if key not in grid_data:
                            grid_data[key] = data
                    else:
                        fail_count += 1
                except Exception:
                    fail_count += 1

                # Rate limiting
                if (i + 1) % 5 == 0:
                    await asyncio.sleep(settings.open_meteo_batch_delay)

            results[model_key] = {"grid": grid_data, "info": model_info}
            logger.info(f"[grid] {model_info['label']}: {len(grid_data)} cells, {fail_count} failures")

        return results

    def parse(self, raw_data: dict[str, dict]) -> list[dict]:
        """Flatten grid data into rows: one per (model, timestamp, lat, lon)."""
        rows = []
        z0 = settings.surface_roughness_z0

        for model_key, entry in raw_data.items():
            grid = entry["grid"]
            for (glat, glon), data in grid.items():
                hourly = data.get("hourly", {})
                times = hourly.get("time", [])
                ws10_list = hourly.get("wind_speed_10m", [])
                wg10_list = hourly.get("wind_gusts_10m", [])
                wd10_list = hourly.get("wind_direction_10m", [])

                for i, t in enumerate(times):
                    ws10 = ws10_list[i] if i < len(ws10_list) else None
                    wg10 = wg10_list[i] if i < len(wg10_list) else None
                    wd10 = wd10_list[i] if i < len(wd10_list) else None

                    rows.append({
                        "model": model_key,
                        "timestamp": t,
                        "lat": glat,
                        "lon": glon,
                        "wind_speed_10m_ms": ws10,
                        "wind_gust_10m_ms": wg10,
                        "wind_dir_10m_deg": wd10,
                    })
        return rows
