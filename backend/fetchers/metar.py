"""METAR + TAF fetcher — Iowa State ASOS archive + OGIMET + NOAA AWC."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from io import StringIO
from typing import Any

import pandas as pd

from backend.analysis.helpers import haversine_km
from backend.analysis.wind_profile import log_wind_profile
from backend.app.config import settings
from backend.fetchers.base import BaseFetcher

logger = logging.getLogger(__name__)

IOWA_ASOS_URL = "https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py"
OGIMET_METAR_URL = "https://www.ogimet.com/cgi-bin/getmetar"
IOWA_TAF_URL = "https://mesonet.agron.iastate.edu/cgi-bin/request/taf.py"
NOAA_TAF_URL = "https://aviationweather.gov/api/data/taf"

# ── Default airport catalog ──
# (icao, name, lat, lon) — distances computed dynamically from target
DEFAULT_AIRPORTS: list[tuple[str, str, float, float]] = [
    ("LELL", "Sabadell Airport", 41.5239, 2.1058),
    ("LEBL", "Barcelona-El Prat Airport", 41.2928, 2.0700),
]


def discover_airports(lat: float, lon: float, radius_km: float = 50,
                      catalog: list[tuple[str, str, float, float]] | None = None
                      ) -> list[dict]:
    """Filter airport catalog by distance, return sorted list."""
    catalog = catalog or DEFAULT_AIRPORTS
    results = []
    for icao, name, alat, alon in catalog:
        dist = haversine_km(lat, lon, alat, alon)
        if dist <= radius_km:
            results.append({
                "icao": icao, "name": name, "lat": alat, "lon": alon,
                "distance_km": round(dist, 2),
            })
    results.sort(key=lambda x: x["distance_km"])
    return results


class MetarIowaFetcher(BaseFetcher):
    """Fetch METAR data from Iowa State University ASOS archive.

    Provides structured CSV with hourly/half-hourly observations.
    Very reliable for historical data.
    """

    name = "metar_iowa"
    ttl_hours = 168  # airport obs don't change retroactively

    def __init__(self, lat: float, lon: float, date: str,
                 airports: list[dict] | None = None, **kwargs):
        super().__init__(lat, lon, date, **kwargs)
        self.airports = airports or discover_airports(lat, lon)

    async def fetch_raw(self) -> dict[str, dict]:
        """Returns {icao: {"df_iowa": parsed_csv_data, "airport": info}}."""
        dt = datetime.strptime(self.date, "%Y-%m-%d")
        results: dict[str, dict] = {}

        for airport in self.airports:
            icao = airport["icao"]
            params = {
                "station": icao,
                "data": "all",
                "year1": str(dt.year), "month1": str(dt.month), "day1": str(dt.day),
                "year2": str(dt.year), "month2": str(dt.month), "day2": str(dt.day),
                "tz": "Etc/UTC",
                "format": "comma",
                "latlon": "yes",
                "elev": "yes",
                "missing": "M",
                "trace": "T",
                "direct": "no",
                "report_type": "3",  # METAR+SPECI
            }
            cache_key = self._make_cache_key("metar_iowa", icao, self.date)
            try:
                # Iowa State returns CSV text, not JSON
                resp = await self.client.get(
                    IOWA_ASOS_URL, params=params, timeout=30.0
                )
                resp.raise_for_status()
                text = resp.text

                # Cache the raw text
                from backend.app.db import set_cached_response
                import json
                await set_cached_response(
                    cache_key, IOWA_ASOS_URL, resp.status_code,
                    json.dumps({"text": text}), self.ttl_hours
                )

                # Parse CSV
                lines = text.strip().split("\n")
                header_idx = None
                for i, line in enumerate(lines):
                    if line.startswith("station"):
                        header_idx = i
                        break
                if header_idx is None:
                    logger.warning(f"[metar_iowa] {icao}: no CSV header found")
                    continue

                csv_text = "\n".join(lines[header_idx:])
                df = pd.read_csv(StringIO(csv_text), na_values=["M", "T", ""])
                results[icao] = {"df": df, "airport": airport}
                logger.info(f"[metar_iowa] {icao}: {len(df)} records")

            except Exception as e:
                logger.warning(f"[metar_iowa] {icao} failed: {e}")

        return results

    def parse(self, raw_data: dict[str, dict]) -> list[dict]:
        """Convert Iowa State CSV rows into standardized observation dicts."""
        all_rows: list[dict] = []
        z0 = settings.surface_roughness_z0
        target_h = settings.target_height_m

        for icao, entry in raw_data.items():
            df = entry["df"]
            airport = entry["airport"]

            for _, row in df.iterrows():
                ts = row.get("valid")
                if pd.isna(ts):
                    continue

                # Wind speed in knots → m/s → km/h
                sknt = row.get("sknt")
                gust_sknt = row.get("gust_sknt") if "gust_sknt" in df.columns else None
                drct = row.get("drct")

                ws_kt = float(sknt) if pd.notna(sknt) else None
                wg_kt = float(gust_sknt) if pd.notna(gust_sknt) else None
                wd = float(drct) if pd.notna(drct) else None

                ws_ms = ws_kt * 0.5144 if ws_kt is not None else None
                wg_ms = wg_kt * 0.5144 if wg_kt is not None else None
                ws_kmh = ws_kt * 1.852 if ws_kt is not None else None
                wg_kmh = wg_kt * 1.852 if wg_kt is not None else None

                # Height correction (METAR anemometers at 10m standard)
                ws_t = log_wind_profile(ws_ms, 10, target_h, z0) if ws_ms else None
                wg_t = log_wind_profile(wg_ms, 10, target_h, z0) if wg_ms else None

                all_rows.append({
                    "source": f"METAR_{icao}",
                    "station_name": airport["name"],
                    "timestamp": str(ts),
                    "lat": airport["lat"],
                    "lon": airport["lon"],
                    "distance_km": airport["distance_km"],
                    "wind_speed_kt": ws_kt,
                    "wind_speed_ms": ws_ms,
                    "wind_speed_kmh": ws_kmh,
                    "wind_gust_kt": wg_kt,
                    "wind_gust_ms": wg_ms,
                    "wind_gust_kmh": wg_kmh,
                    "wind_dir_deg": wd,
                    f"wind_speed_{target_h}m_ms": float(ws_t) if ws_t else None,
                    f"wind_gust_{target_h}m_ms": float(wg_t) if wg_t else None,
                    f"wind_speed_{target_h}m_kmh": float(ws_t) * 3.6 if ws_t else None,
                    f"wind_gust_{target_h}m_kmh": float(wg_t) * 3.6 if wg_t else None,
                })

        logger.info(f"[metar_iowa] Parsed {len(all_rows)} obs from {len(raw_data)} airports")
        return all_rows


class OgimetMetarFetcher(BaseFetcher):
    """Fetch METAR from OGIMET (raw METAR messages, parsed inline)."""

    name = "metar_ogimet"
    ttl_hours = 168

    def __init__(self, lat: float, lon: float, date: str,
                 airports: list[dict] | None = None, **kwargs):
        super().__init__(lat, lon, date, **kwargs)
        self.airports = airports or discover_airports(lat, lon)

    async def fetch_raw(self) -> dict[str, dict]:
        dt = datetime.strptime(self.date, "%Y-%m-%d")
        results: dict[str, dict] = {}

        for airport in self.airports:
            icao = airport["icao"]
            params = {
                "icao": icao,
                "begin": f"{dt.year}{dt.month:02d}{dt.day:02d}0000",
                "end": f"{dt.year}{dt.month:02d}{dt.day:02d}2359",
            }
            cache_key = self._make_cache_key("ogimet_metar", icao, self.date)
            try:
                resp = await self.client.get(
                    OGIMET_METAR_URL, params=params,
                    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
                    timeout=30.0,
                )
                resp.raise_for_status()
                results[icao] = {"text": resp.text, "airport": airport}
            except Exception as e:
                logger.warning(f"[ogimet_metar] {icao}: {e}")

        return results

    def parse(self, raw_data: dict[str, dict]) -> list[dict]:
        """Parse raw METAR strings from OGIMET HTML."""
        all_rows: list[dict] = []
        z0 = settings.surface_roughness_z0
        target_h = settings.target_height_m

        for icao, entry in raw_data.items():
            text = entry["text"]
            airport = entry["airport"]
            metar_pattern = re.findall(r"(METAR|SPECI)\s+(.*?)=", text, re.DOTALL)

            for msg_type, metar_raw in metar_pattern:
                metar = metar_raw.strip().replace("\n", " ")
                time_match = re.search(r"(\d{2})(\d{2})(\d{2})Z", metar)
                wind_match = re.search(r"(\d{3}|VRB)(\d{2,3})(G(\d{2,3}))?KT", metar)

                if not time_match:
                    continue

                hour = int(time_match.group(2))
                minute = int(time_match.group(3))

                dt_base = datetime.strptime(self.date, "%Y-%m-%d")
                ts = dt_base + timedelta(hours=hour, minutes=minute)

                wd = ws_kt = wg_kt = None
                if wind_match:
                    direction = wind_match.group(1)
                    ws_kt = int(wind_match.group(2))
                    wg_kt = int(wind_match.group(4)) if wind_match.group(4) else None
                    wd = int(direction) if direction != "VRB" else None

                ws_ms = ws_kt * 0.5144 if ws_kt is not None else None
                wg_ms = wg_kt * 0.5144 if wg_kt is not None else None
                ws_t = log_wind_profile(ws_ms, 10, target_h, z0) if ws_ms else None
                wg_t = log_wind_profile(wg_ms, 10, target_h, z0) if wg_ms else None

                all_rows.append({
                    "source": f"METAR_{icao}",
                    "station_name": airport["name"],
                    "timestamp": ts.isoformat(),
                    "lat": airport["lat"],
                    "lon": airport["lon"],
                    "distance_km": airport["distance_km"],
                    "wind_dir_deg": wd,
                    "wind_speed_kt": ws_kt,
                    "wind_speed_ms": ws_ms,
                    "wind_speed_kmh": ws_kt * 1.852 if ws_kt else None,
                    "wind_gust_kt": wg_kt,
                    "wind_gust_ms": wg_ms,
                    "wind_gust_kmh": wg_kt * 1.852 if wg_kt else None,
                    f"wind_speed_{target_h}m_ms": float(ws_t) if ws_t else None,
                    f"wind_gust_{target_h}m_ms": float(wg_t) if wg_t else None,
                    "metar_type": msg_type,
                    "raw_metar": metar[:100],
                })

        logger.info(f"[ogimet_metar] Parsed {len(all_rows)} METAR messages")
        return all_rows


class TafFetcher(BaseFetcher):
    """Fetch TAF forecasts from Iowa State archive + NOAA AWC fallback."""

    name = "taf"
    ttl_hours = 168

    def __init__(self, lat: float, lon: float, date: str,
                 airports: list[dict] | None = None, **kwargs):
        super().__init__(lat, lon, date, **kwargs)
        self.airports = airports or discover_airports(lat, lon)

    async def fetch_raw(self) -> dict[str, str]:
        """Returns {icao: taf_text}."""
        dt = datetime.strptime(self.date, "%Y-%m-%d")
        results: dict[str, str] = {}

        for airport in self.airports:
            icao = airport["icao"]

            # Try Iowa State first (best for historical)
            iowa_url = (
                f"{IOWA_TAF_URL}?station={icao}"
                f"&year1={dt.year}&month1={dt.month}&day1={dt.day}"
                f"&year2={dt.year}&month2={dt.month}&day2={dt.day}"
                f"&tz=Etc/UTC&format=csv"
            )
            cache_key = self._make_cache_key("taf", icao, self.date)
            try:
                resp = await self.client.get(iowa_url, timeout=30.0)
                if resp.status_code == 200 and len(resp.text) > 50:
                    results[icao] = resp.text
                    logger.info(f"[taf] {icao}: fetched from Iowa State ({len(resp.text)} chars)")
                    continue
            except Exception:
                pass

            # Fallback: NOAA AWC (only recent TAFs)
            try:
                resp = await self.client.get(
                    NOAA_TAF_URL, params={"ids": icao, "format": "raw"}, timeout=15.0
                )
                if resp.status_code == 200 and resp.text.strip():
                    results[icao] = resp.text
                    logger.info(f"[taf] {icao}: fetched from NOAA AWC")
            except Exception:
                logger.warning(f"[taf] {icao}: no TAF source available")

        return results

    def parse(self, raw_data: dict[str, str]) -> list[dict]:
        """Return raw TAF text keyed by ICAO — parsing done by taf_verify module."""
        return [{"icao": icao, "taf_text": text} for icao, text in raw_data.items()]
