"""XEMA (Meteocat) fetcher — Transparència Catalunya Socrata API."""

from __future__ import annotations

import logging
from typing import Any

import numpy as np
import pandas as pd

from backend.analysis.helpers import haversine_km
from backend.analysis.wind_profile import log_wind_profile
from backend.app.config import settings
from backend.fetchers.base import BaseFetcher

logger = logging.getLogger(__name__)

SOCRATA_BASE = "https://analisi.transparenciacatalunya.cat/resource/nzvn-apee.json"

# Variable codes: 30=mean speed (m/s), 31=mean dir (°), 50=gust speed (m/s), 51=gust dir (°)
XEMA_WIND_VARS: dict[int, str] = {
    30: "wind_speed_ms",
    31: "wind_dir_deg",
    50: "wind_gust_ms",
    51: "gust_dir_deg",
}

# ── Curated XEMA station catalog (Barcelona metropolitan area) ──
# Verified against meteo.cat; anemometer height 10m unless noted.
XEMA_STATIONS: dict[str, dict] = {
    "XV": {"name": "Sant Cugat del Vallès - CAR", "lat": 41.4831, "lon": 2.0796,
            "elev_m": 158, "comarca": "Vallès Occidental", "anem_height_m": 10},
    "XC": {"name": "Castellbisbal", "lat": 41.4789, "lon": 1.9755,
            "elev_m": 147, "comarca": "Vallès Occidental", "anem_height_m": 10},
    "YK": {"name": "Terrassa", "lat": 41.5536, "lon": 1.9901,
            "elev_m": 313, "comarca": "Vallès Occidental", "anem_height_m": 10},
    "XF": {"name": "Sabadell - Parc Agrari", "lat": 41.5657, "lon": 2.0695,
            "elev_m": 258, "comarca": "Vallès Occidental", "anem_height_m": 10},
    "D5": {"name": "Barcelona - Observatori Fabra", "lat": 41.4183, "lon": 2.1244,
            "elev_m": 411, "comarca": "Barcelonès", "anem_height_m": 10},
    "X8": {"name": "Barcelona - Zona Universitària", "lat": 41.3873, "lon": 2.1160,
            "elev_m": 81, "comarca": "Barcelonès", "anem_height_m": 10},
    "X4": {"name": "Barcelona - el Raval", "lat": 41.3826, "lon": 2.1674,
            "elev_m": 33, "comarca": "Barcelonès", "anem_height_m": 10},
    "VY": {"name": "Viladecavalls", "lat": 41.5567, "lon": 1.9377,
            "elev_m": 277, "comarca": "Vallès Occidental", "anem_height_m": 10},
    "D3": {"name": "Vallirana", "lat": 41.3820, "lon": 1.9356,
            "elev_m": 252, "comarca": "Baix Llobregat", "anem_height_m": 10},
    "YO": {"name": "Sant Sadurní d'Anoia", "lat": 41.4353, "lon": 1.7932,
            "elev_m": 155, "comarca": "Alt Penedès", "anem_height_m": 2},
    "XL": {"name": "el Prat de Llobregat", "lat": 41.3405, "lon": 2.0802,
            "elev_m": 8, "comarca": "Baix Llobregat", "anem_height_m": 10},
    "Y7": {"name": "Port Barcelona - Bocana Sud", "lat": 41.3173, "lon": 2.1654,
            "elev_m": 3, "comarca": "Baix Llobregat", "anem_height_m": 10},
    "YQ": {"name": "Port Barcelona - ZAL Prat", "lat": 41.3193, "lon": 2.1372,
            "elev_m": 6, "comarca": "Baix Llobregat", "anem_height_m": 10},
    "D2": {"name": "Vacarisses", "lat": 41.5925, "lon": 1.9150,
            "elev_m": 343, "comarca": "Vallès Occidental", "anem_height_m": 10},
    "VU": {"name": "Rellinars", "lat": 41.6329, "lon": 1.9172,
            "elev_m": 421, "comarca": "Vallès Occidental", "anem_height_m": 10},
    "VV": {"name": "Sant Llorenç Savall", "lat": 41.6813, "lon": 2.0265,
            "elev_m": 528, "comarca": "Vallès Occidental", "anem_height_m": 10},
    "X9": {"name": "Caldes de Montbui", "lat": 41.6127, "lon": 2.1684,
            "elev_m": 176, "comarca": "Vallès Oriental", "anem_height_m": 10},
    "XG": {"name": "Parets del Vallès", "lat": 41.5673, "lon": 2.2262,
            "elev_m": 123, "comarca": "Vallès Oriental", "anem_height_m": 10},
    "WU": {"name": "Badalona - Museu", "lat": 41.4522, "lon": 2.2476,
            "elev_m": 42, "comarca": "Barcelonès", "anem_height_m": 10},
    "UF": {"name": "PN del Garraf - el Rascler", "lat": 41.2883, "lon": 1.9078,
            "elev_m": 573, "comarca": "Baix Llobregat", "anem_height_m": 10},
    "CE": {"name": "els Hostalets de Pierola", "lat": 41.5311, "lon": 1.8081,
            "elev_m": 316, "comarca": "Anoia", "anem_height_m": 10},
    "WN": {"name": "Montserrat - Sant Dimes", "lat": 41.5954, "lon": 1.8375,
            "elev_m": 916, "comarca": "Bages", "anem_height_m": 10},
    "YY": {"name": "Viladecans - les Filipines", "lat": 41.2880, "lon": 2.0449,
            "elev_m": 2, "comarca": "Baix Llobregat", "anem_height_m": 10},
    "YM": {"name": "Granollers", "lat": 41.6092, "lon": 2.2984,
            "elev_m": 210, "comarca": "Vallès Oriental", "anem_height_m": 10},
}


def get_nearby_stations(
    lat: float, lon: float, radius_km: float | None = None,
    catalog: dict[str, dict] | None = None,
) -> list[tuple[str, dict]]:
    """Return XEMA stations within radius, sorted by distance."""
    catalog = catalog or XEMA_STATIONS
    radius_km = radius_km or settings.search_radius_km
    results = []
    for code, info in catalog.items():
        dist = haversine_km(lat, lon, info["lat"], info["lon"])
        info_copy = {**info, "distance_km": round(dist, 2)}
        if dist <= radius_km:
            results.append((code, info_copy))
    results.sort(key=lambda x: x[1]["distance_km"])
    return results


class XemaFetcher(BaseFetcher):
    """Fetch half-hourly wind data from XEMA Socrata API (Transparència Catalunya)."""

    name = "xema"
    ttl_hours = 24  # historical data is stable

    def __init__(self, lat: float, lon: float, date: str,
                 station_codes: list[str] | None = None,
                 search_radius_km: float | None = None, **kwargs):
        super().__init__(lat, lon, date, **kwargs)
        if station_codes:
            self.stations = [(c, XEMA_STATIONS[c]) for c in station_codes if c in XEMA_STATIONS]
        else:
            self.stations = get_nearby_stations(lat, lon, search_radius_km)
        logger.info(f"[xema] {len(self.stations)} stations within radius")

    async def fetch_raw(self) -> dict[str, list[dict]]:
        """Returns {station_code: [raw_records]}."""
        results: dict[str, list[dict]] = {}
        for code, info in self.stations:
            all_records: list[dict] = []
            for var_code, col_name in XEMA_WIND_VARS.items():
                url = SOCRATA_BASE
                params = {
                    "codi_estacio": code,
                    "$where": f"data_lectura between '{self.date}T00:00:00' and '{self.date}T23:59:59'",
                    "codi_variable": str(var_code),
                    "$limit": "5000",
                }
                cache_key = self._make_cache_key("xema", code, str(var_code), self.date)
                try:
                    data = await self._cached_get(
                        url, params=params,
                        headers={"Accept": "application/json"},
                        cache_key=cache_key, ttl=self.ttl_hours,
                    )
                    if isinstance(data, list):
                        for rec in data:
                            all_records.append({
                                "timestamp": rec.get("data_lectura"),
                                "variable": col_name,
                                "value": float(rec.get("valor_lectura", 0)),
                                "estat": rec.get("codi_estat", ""),
                            })
                except Exception as e:
                    logger.warning(f"[xema] {code} var {var_code}: {e}")

            if all_records:
                results[code] = all_records
                logger.info(f"[xema] {code} ({info['name']}): {len(all_records)} records")
            else:
                logger.info(f"[xema] {code} ({info['name']}): NO DATA")
        return results

    def parse(self, raw_data: dict[str, list[dict]]) -> list[dict]:
        """Pivot raw records into rows with all wind variables per timestamp."""
        all_rows: list[dict] = []
        z0 = settings.surface_roughness_z0
        target_h = settings.target_height_m

        for code, records in raw_data.items():
            if not records:
                continue

            info = dict(XEMA_STATIONS.get(code, {}))
            anem_h = info.get("anem_height_m", 10)
            dist_km = haversine_km(self.lat, self.lon, info.get("lat", 0), info.get("lon", 0))

            # Pivot: one row per timestamp
            df = pd.DataFrame(records)
            if df.empty:
                continue

            df_pivot = df.pivot_table(
                index="timestamp", columns="variable", values="value", aggfunc="first"
            ).reset_index()
            df_pivot["timestamp"] = pd.to_datetime(df_pivot["timestamp"])
            df_pivot = df_pivot.sort_values("timestamp").reset_index(drop=True)

            for col_name in XEMA_WIND_VARS.values():
                if col_name not in df_pivot.columns:
                    df_pivot[col_name] = np.nan

            for _, row in df_pivot.iterrows():
                ws = row.get("wind_speed_ms")
                wg = row.get("wind_gust_ms")
                wd = row.get("wind_dir_deg")

                # Height-correct to target
                ws_t = log_wind_profile(ws, anem_h, target_h, z0) if pd.notna(ws) else None
                wg_t = log_wind_profile(wg, anem_h, target_h, z0) if pd.notna(wg) else None

                all_rows.append({
                    "source": f"XEMA_{code}",
                    "station_code": code,
                    "station_name": info.get("name", code),
                    "timestamp": row["timestamp"].isoformat(),
                    "lat": info.get("lat"),
                    "lon": info.get("lon"),
                    "elev_m": info.get("elev_m"),
                    "anem_height_m": anem_h,
                    "distance_km": round(dist_km, 2),
                    "wind_speed_ms": float(ws) if pd.notna(ws) else None,
                    "wind_gust_ms": float(wg) if pd.notna(wg) else None,
                    "wind_dir_deg": float(wd) if pd.notna(wd) else None,
                    f"wind_speed_{target_h}m_ms": float(ws_t) if ws_t is not None else None,
                    f"wind_gust_{target_h}m_ms": float(wg_t) if wg_t is not None else None,
                    "wind_speed_kmh": float(ws) * 3.6 if pd.notna(ws) else None,
                    "wind_gust_kmh": float(wg) * 3.6 if pd.notna(wg) else None,
                })

        logger.info(f"[xema] Parsed {len(all_rows)} total rows from {len(raw_data)} stations")
        return all_rows
