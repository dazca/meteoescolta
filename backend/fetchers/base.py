"""Base fetcher — abstract class with HTTP caching, retries, and rate limiting."""

from __future__ import annotations

import hashlib
import json
import logging
from abc import ABC, abstractmethod
from typing import Any, Optional

import httpx
import pandas as pd

from backend.app.config import settings
from backend.app.db import get_cached_response, set_cached_response

logger = logging.getLogger(__name__)


class BaseFetcher(ABC):
    """
    All data-source fetchers inherit from this.
    
    Subclasses implement:
        - fetch_raw()  → fetch + return raw API response(s)
        - parse()      → transform raw response into a list[dict] / DataFrame
        - cache_key()  → unique key for HTTP caching
        - ttl_hours    → how long cached responses remain valid
    """

    name: str = "base"
    ttl_hours: int = 24  # override per source

    def __init__(self, lat: float, lon: float, date: str, radius_km: float = 30.0):
        self.lat = lat
        self.lon = lon
        self.date = date
        self.radius_km = radius_km
        self._client: Optional[httpx.AsyncClient] = None

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(30.0, connect=10.0),
                headers={"User-Agent": settings.user_agent},
                follow_redirects=True,
            )
        return self._client

    async def close(self) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None

    # ── Cache helpers ──

    def _make_cache_key(self, *parts: str) -> str:
        raw = f"{self.name}|{'|'.join(str(p) for p in parts)}"
        return hashlib.sha256(raw.encode()).hexdigest()[:32]

    async def _cached_get(
        self,
        url: str,
        params: Optional[dict] = None,
        headers: Optional[dict] = None,
        cache_key: Optional[str] = None,
        ttl: Optional[int] = None,
    ) -> dict | str:
        """GET with transparent caching. Returns parsed JSON or raw text."""
        if cache_key is None:
            cache_key = self._make_cache_key(url, json.dumps(params or {}, sort_keys=True))

        # Check cache
        cached = await get_cached_response(cache_key)
        if cached is not None:
            logger.debug(f"[{self.name}] Cache HIT: {cache_key[:12]}…")
            try:
                return json.loads(cached)
            except json.JSONDecodeError:
                return cached

        # Fetch with retries
        last_error = None
        for attempt in range(3):
            try:
                resp = await self.client.get(url, params=params, headers=headers)
                resp.raise_for_status()

                body = resp.text
                await set_cached_response(
                    cache_key, url, resp.status_code, body, ttl or self.ttl_hours
                )

                try:
                    return json.loads(body)
                except json.JSONDecodeError:
                    return body

            except httpx.HTTPStatusError as e:
                logger.warning(f"[{self.name}] HTTP {e.response.status_code} on attempt {attempt + 1}: {url}")
                last_error = e
                if e.response.status_code in (429, 503):
                    import asyncio
                    await asyncio.sleep(2 ** attempt)
                else:
                    break
            except (httpx.ConnectError, httpx.ReadTimeout) as e:
                logger.warning(f"[{self.name}] Connection error attempt {attempt + 1}: {e}")
                last_error = e
                import asyncio
                await asyncio.sleep(1)

        raise RuntimeError(f"[{self.name}] Failed after 3 attempts for {url}: {last_error}")

    # ── Abstract interface ──

    @abstractmethod
    async def fetch_raw(self) -> Any:
        """Fetch raw data from external API(s). Returns source-specific structure."""
        ...

    @abstractmethod
    def parse(self, raw_data: Any) -> list[dict]:
        """Parse raw response into a flat list of observation dicts."""
        ...

    async def run(self) -> list[dict]:
        """Fetch + parse pipeline. Returns list of standardized dicts."""
        try:
            raw = await self.fetch_raw()
            return self.parse(raw)
        except Exception as e:
            logger.error(f"[{self.name}] Error: {e}")
            return []
        finally:
            await self.close()
