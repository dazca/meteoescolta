"""Meteoclimatic network — XML bulk feed for citizen-science weather stations."""

from __future__ import annotations

import asyncio
import logging
import time
import xml.etree.ElementTree as ET
from typing import Any

from backend.analysis.helpers import haversine_km
from backend.app.config import settings
from backend.fetchers.base import BaseFetcher

logger = logging.getLogger(__name__)

# ── Known postal code → (lat, lon) for Barcelona province ──
# Pre-loaded to avoid Nominatim rate-limiting.
# For other regions, Nominatim geocoding is used as fallback.
POSTAL_CODE_COORDS: dict[str, tuple[float, float]] = {
    "08001": (41.3818, 2.1685), "08002": (41.3840, 2.1760), "08003": (41.3830, 2.1870),
    "08004": (41.3710, 2.1600), "08005": (41.3900, 2.1970), "08006": (41.3980, 2.1530),
    "08007": (41.3920, 2.1650), "08008": (41.3930, 2.1650), "08009": (41.3950, 2.1730),
    "08010": (41.3970, 2.1750), "08011": (41.3870, 2.1610), "08012": (41.4090, 2.1570),
    "08013": (41.4110, 2.1770), "08014": (41.3800, 2.1420), "08015": (41.3820, 2.1520),
    "08016": (41.4290, 2.1770), "08017": (41.4120, 2.1350), "08018": (41.4110, 2.1970),
    "08019": (41.4170, 2.2010), "08020": (41.4100, 2.1880), "08021": (41.3970, 2.1460),
    "08022": (41.4100, 2.1300), "08023": (41.4200, 2.1460), "08024": (41.4150, 2.1630),
    "08025": (41.4040, 2.1690), "08026": (41.4190, 2.1810), "08027": (41.4210, 2.1700),
    "08028": (41.3900, 2.1340), "08029": (41.3880, 2.1280), "08030": (41.4300, 2.1950),
    "08031": (41.4390, 2.1870), "08032": (41.4370, 2.1740), "08033": (41.4450, 2.1760),
    "08034": (41.3930, 2.1170), "08035": (41.4200, 2.1490), "08036": (41.3910, 2.1570),
    "08037": (41.3990, 2.1680), "08038": (41.3690, 2.1550), "08039": (41.3660, 2.1800),
    "08040": (41.3600, 2.1680), "08041": (41.3590, 2.1440), "08042": (41.4440, 2.1680),
    "08100": (41.5480, 2.0875), "08110": (41.5250, 2.1000), "08112": (41.5080, 2.1150),
    "08120": (41.4390, 2.2070), "08130": (41.4300, 2.1400), "08140": (41.4500, 2.1750),
    "08150": (41.4580, 2.0900), "08160": (41.4780, 2.0350), "08170": (41.4680, 2.0350),
    "08180": (41.4710, 1.9760), "08190": (41.4650, 2.0420), "08191": (41.4900, 2.0310),
    "08192": (41.5090, 2.0810), "08193": (41.4730, 2.0960), "08194": (41.4850, 2.0800),
    "08195": (41.4680, 2.0500), "08196": (41.4520, 2.0700), "08200": (41.5670, 2.0060),
    "08210": (41.5570, 1.8560), "08220": (41.5280, 1.9010), "08230": (41.5070, 2.0670),
    "08240": (41.6800, 2.0280), "08250": (41.6100, 2.0250), "08260": (41.6190, 1.8850),
    "08270": (41.6750, 1.8490), "08290": (41.6090, 2.1310),
    "08300": (41.5380, 2.4200), "08310": (41.4560, 2.3750), "08320": (41.4470, 2.2440),
    "08330": (41.4680, 2.2520), "08340": (41.4420, 2.3060), "08350": (41.4400, 2.3000),
    "08360": (41.4630, 2.4080), "08370": (41.4120, 2.3350), "08380": (41.5100, 2.3600),
    "08390": (41.4560, 2.4520), "08400": (41.6100, 2.2940), "08410": (41.5830, 2.2530),
    "08420": (41.5250, 2.3250), "08430": (41.4600, 2.3310), "08440": (41.4830, 2.3100),
    "08450": (41.4660, 2.2740), "08460": (41.5200, 2.3500), "08470": (41.4690, 2.3300),
    "08480": (41.6300, 2.3400), "08490": (41.6800, 2.4000),
    "08500": (41.8700, 2.2500), "08510": (41.8830, 2.2300), "08520": (41.8190, 2.1930),
    "08530": (41.8700, 2.3200), "08540": (41.8070, 2.2540), "08550": (41.8400, 2.3700),
    "08560": (41.6600, 2.0900), "08570": (41.7230, 2.0360), "08580": (41.7500, 2.1250),
    "08590": (41.7600, 2.0800), "08600": (41.5900, 2.0250), "08610": (41.6150, 2.0650),
    "08620": (41.5850, 2.0450), "08630": (41.5950, 2.0750), "08640": (41.6050, 2.0350),
    "08650": (41.5700, 2.0650), "08660": (41.5750, 2.0500), "08670": (41.5650, 2.0300),
    "08690": (41.4350, 1.9350), "08700": (41.5330, 1.8170), "08710": (41.5060, 1.8100),
    "08720": (41.4350, 1.7930), "08730": (41.4240, 1.7810), "08740": (41.4530, 1.8560),
    "08750": (41.4720, 1.8790), "08760": (41.4780, 1.8640), "08770": (41.4540, 1.8390),
    "08780": (41.4680, 1.9060), "08800": (41.4500, 1.6200), "08810": (41.3770, 1.8970),
    "08820": (41.3540, 2.0980), "08830": (41.3470, 2.0600), "08840": (41.3500, 2.0400),
    "08850": (41.3200, 2.0790), "08860": (41.3090, 1.9730), "08870": (41.3430, 2.2240),
    "08880": (41.3255, 2.1300), "08890": (41.2950, 2.1100),
    "08900": (41.3470, 2.1010), "08910": (41.4280, 2.2090), "08920": (41.4250, 2.1580),
    "08930": (41.4050, 2.1340), "08940": (41.3630, 2.1050), "08950": (41.3950, 2.0890),
    "08960": (41.3920, 2.0700), "08970": (41.4080, 2.1050), "08980": (41.3970, 2.0500),
}

# ── Meteoclimatic region codes by country ──
# Spain: ESCAT = Cataluña, ESAND = Andalucía, ESMAD = Madrid, etc.
# Users can supply custom regions.
DEFAULT_REGION = "ESCAT08"  # Barcelona province


def extract_postal_code(station_id: str) -> str | None:
    """Extract 5-digit postal code from Meteoclimatic station ID.
    Format: ESCAT08|00000|XXXXX|S → postal code at chars 12:17"""
    if len(station_id) >= 17:
        return station_id[12:17]
    return None


class MeteoclimaticFetcher(BaseFetcher):
    """Fetch real-time weather data from Meteoclimatic XML bulk feed.

    NOTE: Meteoclimatic only provides current readings — no historical data.
    For forensic analysis, this source is only useful if data was captured
    during the event, or retrieved from the meteoclimaticR R-package archive.
    """

    name = "meteoclimatic"
    ttl_hours = 1  # real-time data, re-fetch frequently

    def __init__(self, lat: float, lon: float, date: str,
                 region: str = DEFAULT_REGION,
                 search_radius_km: float | None = None, **kwargs):
        super().__init__(lat, lon, date, **kwargs)
        self.region = region
        self.search_radius_km = search_radius_km or settings.search_radius_km

    async def fetch_raw(self) -> bytes | None:
        """Fetch the XML bulk feed for the configured region."""
        url = f"https://www.meteoclimatic.net/feed/xml/{self.region}"
        cache_key = self._make_cache_key("meteoclimatic", self.region)
        try:
            # Use text cache — XML payload is typically ~100 KB
            data = await self._cached_get(url, cache_key=cache_key, ttl=self.ttl_hours)
            if isinstance(data, str):
                return data.encode("utf-8")
            if isinstance(data, bytes):
                return data
            # API response came as JSON-decoded string
            return None
        except Exception as e:
            logger.warning(f"[meteoclimatic] {self.region} failed: {e}")
            return None

    def _parse_xml(self, xml_bytes: bytes) -> list[dict]:
        """Parse raw XML into list of station dicts."""
        root = ET.fromstring(xml_bytes)
        stations_el = root.find("stations")
        if stations_el is None:
            return []

        stations: list[dict] = []
        for st in stations_el.findall("station"):
            sid = (st.findtext("id") or "").strip()
            location = (st.findtext("location") or "").strip()
            pub_date = (st.findtext("pubDate") or "").strip()
            qos = (st.findtext("QOS") or "0").strip()

            stdata = st.find("stationdata")
            wind_el = stdata.find("wind") if stdata is not None else None
            has_wind = wind_el is not None

            wind_now = wind_gust = wind_dir = temp_now = None
            if has_wind:
                try: wind_now = float(wind_el.findtext("now", ""))
                except (ValueError, TypeError): pass
                try: wind_gust = float(wind_el.findtext("max", ""))
                except (ValueError, TypeError): pass
                try: wind_dir = float(wind_el.findtext("azimuth", ""))
                except (ValueError, TypeError): pass

            if stdata is not None:
                temp_el = stdata.find("temperature")
                if temp_el is not None:
                    try: temp_now = float(temp_el.findtext("now", ""))
                    except (ValueError, TypeError): pass

            postal = extract_postal_code(sid)
            lat, lon = None, None
            if postal and postal in POSTAL_CODE_COORDS:
                lat, lon = POSTAL_CODE_COORDS[postal]

            stations.append({
                "id": sid,
                "name": location,
                "postal_code": postal,
                "lat": lat,
                "lon": lon,
                "has_wind": has_wind,
                "wind_speed_kmh": wind_now,
                "wind_gust_kmh": wind_gust,
                "wind_dir_deg": wind_dir,
                "temp_c": temp_now,
                "qos": int(qos) if qos.isdigit() else 0,
                "pub_date": pub_date,
            })
        return stations

    async def geocode_missing(self, stations: list[dict]) -> int:
        """Geocode stations without coords via Nominatim (async, 1 req/sec)."""
        geocoded = 0
        for st in stations:
            if st["lat"] is not None or not st["postal_code"]:
                continue
            pc_num = int(st["postal_code"]) if st["postal_code"].isdigit() else 0
            if pc_num < 1000 or pc_num > 99999:
                continue

            try:
                await asyncio.sleep(1.1)  # Nominatim rate limit
                params = {
                    "postalcode": st["postal_code"],
                    "country": "Spain",
                    "format": "json",
                    "limit": 1,
                }
                headers = {"User-Agent": "WindScout/1.0 (research)"}
                cache_key = self._make_cache_key("nominatim", st["postal_code"])
                data = await self._cached_get(
                    "https://nominatim.openstreetmap.org/search",
                    params=params, headers=headers, cache_key=cache_key, ttl=24 * 30,
                )
                if isinstance(data, list) and data:
                    st["lat"] = float(data[0]["lat"])
                    st["lon"] = float(data[0]["lon"])
                    geocoded += 1
            except Exception:
                pass
        return geocoded

    def parse(self, raw_data: bytes | None) -> list[dict]:
        """Parse XML, filter by radius, return station list."""
        if not raw_data:
            return []

        all_stations = self._parse_xml(raw_data)
        with_wind = [s for s in all_stations if s["has_wind"]]

        nearby: list[dict] = []
        for s in with_wind:
            if s["lat"] is None or s["lon"] is None:
                continue
            dist = haversine_km(self.lat, self.lon, s["lat"], s["lon"])
            s["dist_km"] = round(dist, 2)
            if dist <= self.search_radius_km:
                nearby.append(s)

        nearby.sort(key=lambda x: x["dist_km"])
        logger.info(
            f"[meteoclimatic] {self.region}: {len(all_stations)} total, "
            f"{len(with_wind)} with anemometer, {len(nearby)} within {self.search_radius_km} km"
        )
        return nearby
