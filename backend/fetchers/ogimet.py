"""OGIMET SYNOP fetcher — WMO SYNOP decoded observations."""

from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any

from bs4 import BeautifulSoup

from backend.analysis.helpers import haversine_km
from backend.app.config import settings
from backend.fetchers.base import BaseFetcher

logger = logging.getLogger(__name__)

OGIMET_SYNOP_URL = "https://www.ogimet.com/cgi-bin/gsynres"

# ── Default WMO SYNOP stations near Barcelona ──
DEFAULT_SYNOP_STATIONS: dict[str, dict] = {
    "08178": {"name": "Sabadell Aerodrome", "lat": 41.5239, "lon": 2.1058},
    "08181": {"name": "Barcelona Airport", "lat": 41.2928, "lon": 2.0700},
    "08180": {"name": "Barcelona (Fabra Observatory)", "lat": 41.4183, "lon": 2.1244},
}


def discover_synop_stations(
    lat: float, lon: float, radius_km: float = 50,
    catalog: dict[str, dict] | None = None,
) -> list[tuple[str, dict]]:
    """Filter station catalog by distance, return sorted list."""
    catalog = catalog or DEFAULT_SYNOP_STATIONS
    results = []
    for wmo_id, info in catalog.items():
        dist = haversine_km(lat, lon, info["lat"], info["lon"])
        if dist <= radius_km:
            info_c = {**info, "distance_km": round(dist, 2)}
            results.append((wmo_id, info_c))
    results.sort(key=lambda x: x[1]["distance_km"])
    return results


class OgimetSynopFetcher(BaseFetcher):
    """Fetch decoded SYNOP data from OGIMET for a specific date.

    SYNOP reports are issued every 3 hours (00, 03, 06, … 21 UTC).
    Contains wind direction/speed, gusts, temperature, pressure, etc.
    """

    name = "ogimet_synop"
    ttl_hours = 168  # historical SYNOP are immutable

    def __init__(self, lat: float, lon: float, date: str,
                 station_ids: list[str] | None = None,
                 search_radius_km: float = 50, **kwargs):
        super().__init__(lat, lon, date, **kwargs)
        if station_ids:
            all_stations = discover_synop_stations(lat, lon, radius_km=200)
            self.stations = [(sid, info) for sid, info in all_stations if sid in station_ids]
        else:
            self.stations = discover_synop_stations(lat, lon, search_radius_km)

    async def fetch_raw(self) -> dict[str, dict]:
        """Returns {wmo_id: {"html": str, "station": info}}."""
        dt = datetime.strptime(self.date, "%Y-%m-%d")
        results: dict[str, dict] = {}

        for wmo_id, info in self.stations:
            params = {
                "ind": wmo_id,
                "nession": "9999",
                "ano": str(dt.year),
                "mes": f"{dt.month:02d}",
                "day": f"{dt.day:02d}",
                "hora": "23",
                "lang": "en",
                "decoded": "yes",
            }
            cache_key = self._make_cache_key("synop", wmo_id, self.date)
            try:
                resp = await self.client.get(
                    OGIMET_SYNOP_URL, params=params,
                    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
                    timeout=30.0,
                )
                resp.raise_for_status()
                results[wmo_id] = {"html": resp.text, "station": info}
                logger.info(f"[synop] {wmo_id} ({info['name']}): fetched ({len(resp.text)} chars)")
            except Exception as e:
                logger.warning(f"[synop] {wmo_id} failed: {e}")

        return results

    def parse(self, raw_data: dict[str, dict]) -> list[dict]:
        """Parse OGIMET decoded SYNOP HTML pages."""
        all_rows: list[dict] = []

        for wmo_id, entry in raw_data.items():
            html = entry["html"]
            info = entry["station"]

            # ----- Try table parsing -----
            table_records = self._parse_tables(html)

            # ----- Try text-based parsing -----
            text_records = self._parse_text(html)

            records = table_records or text_records

            for rec in records:
                rec["source"] = f"SYNOP_{wmo_id}"
                rec["station_name"] = info["name"]
                rec["lat"] = info["lat"]
                rec["lon"] = info["lon"]
                rec["distance_km"] = info.get("distance_km")
                all_rows.append(rec)

            logger.info(
                f"[synop] {wmo_id}: {len(table_records)} table + "
                f"{len(text_records)} text records"
            )

        return all_rows

    @staticmethod
    def _parse_tables(html: str) -> list[dict]:
        """Extract wind data from decoded SYNOP HTML tables."""
        soup = BeautifulSoup(html, "lxml")
        records: list[dict] = []

        for table in soup.find_all("table"):
            rows = table.find_all("tr")
            header_row = None
            for row in rows:
                cells = row.find_all(["th", "td"])
                cell_texts = [c.get_text(strip=True) for c in cells]

                if any("wind" in t.lower() or "ff" in t.lower() or "dd" in t.lower()
                       for t in cell_texts):
                    header_row = cell_texts
                    continue

                if header_row and len(cell_texts) >= 3:
                    record: dict[str, Any] = {}
                    for i, val in enumerate(cell_texts):
                        if i < len(header_row):
                            record[header_row[i]] = val
                    if record:
                        records.append(record)

        return records

    @staticmethod
    def _parse_text(html: str) -> list[dict]:
        """Fallback: parse wind info from decoded SYNOP plain text."""
        soup = BeautifulSoup(html, "lxml")
        text = soup.get_text()
        records: list[dict] = []

        lines = text.split("\n")
        for line in lines:
            time_match = re.match(
                r".*?(\d{2})/(\d{2})/(\d{4})\s+(\d{2}):(\d{2}).*", line
            )
            wind_match = re.findall(
                r"(\d+)\s*(?:°|deg)\s+(\d+[\.,]?\d*)\s*(?:kt|kn|m/s|km/h)", line
            )
            if time_match and wind_match:
                records.append({
                    "hour": int(time_match.group(4)),
                    "wind_dir_deg": float(wind_match[0][0]),
                    "wind_speed": float(wind_match[0][1].replace(",", ".")),
                })

        return records
