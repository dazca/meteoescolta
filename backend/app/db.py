"""SQLite database layer — async via aiosqlite, sync fallback for CLI."""

from __future__ import annotations

import json
import sqlite3
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import aiosqlite

from backend.app.config import settings

SCHEMA_VERSION = 1

SCHEMA_SQL = """
-- Analyses (one row per forensic report)
CREATE TABLE IF NOT EXISTS analyses (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    lat         REAL    NOT NULL,
    lon         REAL    NOT NULL,
    date        TEXT    NOT NULL,
    label       TEXT    DEFAULT '',
    status      TEXT    DEFAULT 'pending',
    radius_km   REAL    DEFAULT 30,
    created_at  TEXT    DEFAULT (datetime('now')),
    completed_at TEXT
);

-- Stations discovered for an analysis
CREATE TABLE IF NOT EXISTS stations (
    id              TEXT    NOT NULL,
    analysis_id     INTEGER NOT NULL,
    source_type     TEXT    NOT NULL,
    name            TEXT,
    lat             REAL,
    lon             REAL,
    elevation_m     REAL,
    anem_height_m   REAL    DEFAULT 10,
    distance_km     REAL,
    has_data        INTEGER DEFAULT 0,
    reliability     REAL,
    reliability_json TEXT,
    PRIMARY KEY (id, analysis_id),
    FOREIGN KEY (analysis_id) REFERENCES analyses(id)
);

-- Wind observations (time series from METAR, XEMA, etc.)
CREATE TABLE IF NOT EXISTS wind_observations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    analysis_id INTEGER NOT NULL,
    source      TEXT    NOT NULL,
    station_id  TEXT    NOT NULL,
    timestamp   TEXT    NOT NULL,
    wind_speed_ms  REAL,
    wind_gust_ms   REAL,
    wind_dir_deg   REAL,
    height_m       REAL DEFAULT 10,
    extra_json     TEXT,
    FOREIGN KEY (analysis_id) REFERENCES analyses(id)
);
CREATE INDEX IF NOT EXISTS idx_obs_analysis ON wind_observations(analysis_id, source);

-- Model time series data (Open-Meteo, hi-res, etc.)
CREATE TABLE IF NOT EXISTS model_timeseries (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    analysis_id INTEGER NOT NULL,
    source      TEXT    NOT NULL,
    timestamp   TEXT    NOT NULL,
    wind_speed_10m_ms  REAL,
    wind_speed_100m_ms REAL,
    wind_gust_10m_ms   REAL,
    wind_dir_10m_deg   REAL,
    extra_json         TEXT,
    FOREIGN KEY (analysis_id) REFERENCES analyses(id)
);
CREATE INDEX IF NOT EXISTS idx_model_analysis ON model_timeseries(analysis_id, source);

-- Spatial grid data (for heatmaps) — stored per model+hour
CREATE TABLE IF NOT EXISTS spatial_grid (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    analysis_id INTEGER NOT NULL,
    model       TEXT    NOT NULL,
    timestamp   TEXT    NOT NULL,
    lat         REAL    NOT NULL,
    lon         REAL    NOT NULL,
    wind_speed_10m_ms REAL,
    wind_gust_10m_ms  REAL,
    wind_dir_10m_deg  REAL,
    extra_json        TEXT,
    FOREIGN KEY (analysis_id) REFERENCES analyses(id)
);
CREATE INDEX IF NOT EXISTS idx_grid_analysis ON spatial_grid(analysis_id, model, timestamp);

-- HTTP response cache (raw responses for replay/debug)
CREATE TABLE IF NOT EXISTS http_cache (
    cache_key   TEXT PRIMARY KEY,
    url         TEXT NOT NULL,
    status_code INTEGER,
    body        TEXT,
    fetched_at  TEXT DEFAULT (datetime('now')),
    ttl_hours   INTEGER DEFAULT 24
);

-- Schema version tracking
CREATE TABLE IF NOT EXISTS schema_meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""


def _init_sync(db_path: Path) -> None:
    """Create tables synchronously (for CLI / startup)."""
    conn = sqlite3.connect(str(db_path))
    conn.executescript(SCHEMA_SQL)
    conn.execute(
        "INSERT OR REPLACE INTO schema_meta (key, value) VALUES (?, ?)",
        ("version", str(SCHEMA_VERSION)),
    )
    conn.commit()
    conn.close()


async def _init_async(db_path: Path) -> None:
    """Create tables asynchronously."""
    async with aiosqlite.connect(str(db_path)) as db:
        await db.executescript(SCHEMA_SQL)
        await db.execute(
            "INSERT OR REPLACE INTO schema_meta (key, value) VALUES (?, ?)",
            ("version", str(SCHEMA_VERSION)),
        )
        await db.commit()


# ── Public API ──

def init_db() -> None:
    """Initialize DB synchronously (call at startup)."""
    _init_sync(settings.db_path)


@asynccontextmanager
async def get_db():
    """Async context manager yielding an aiosqlite connection."""
    db = await aiosqlite.connect(str(settings.db_path))
    db.row_factory = aiosqlite.Row
    try:
        yield db
    finally:
        await db.close()


@contextmanager
def get_db_sync():
    """Sync context manager yielding a sqlite3 connection."""
    conn = sqlite3.connect(str(settings.db_path))
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


# ── Convenience helpers ──

async def create_analysis(lat: float, lon: float, date: str, label: str = "", radius_km: float = 30.0) -> int:
    async with get_db() as db:
        cursor = await db.execute(
            "INSERT INTO analyses (lat, lon, date, label, radius_km) VALUES (?, ?, ?, ?, ?)",
            (lat, lon, date, label, radius_km),
        )
        await db.commit()
        return cursor.lastrowid


async def update_analysis_status(analysis_id: int, status: str, completed_at: Optional[str] = None) -> None:
    async with get_db() as db:
        if completed_at:
            await db.execute(
                "UPDATE analyses SET status=?, completed_at=? WHERE id=?",
                (status, completed_at, analysis_id),
            )
        else:
            await db.execute("UPDATE analyses SET status=? WHERE id=?", (status, analysis_id))
        await db.commit()


async def get_analysis(analysis_id: int) -> Optional[dict]:
    async with get_db() as db:
        row = await db.execute_fetchall("SELECT * FROM analyses WHERE id=?", (analysis_id,))
        if row:
            return dict(row[0])
        return None


async def save_station(analysis_id: int, station: dict) -> None:
    async with get_db() as db:
        await db.execute(
            """INSERT OR REPLACE INTO stations 
               (id, analysis_id, source_type, name, lat, lon, elevation_m, anem_height_m, 
                distance_km, has_data, reliability, reliability_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                station["id"], analysis_id, station["source_type"],
                station.get("name"), station.get("lat"), station.get("lon"),
                station.get("elevation_m"), station.get("anem_height_m", 10),
                station.get("distance_km"), int(station.get("has_data", False)),
                station.get("reliability"), json.dumps(station.get("reliability_detail")),
            ),
        )
        await db.commit()


async def save_observations(analysis_id: int, rows: list[dict]) -> int:
    """Batch insert wind observations. Returns count inserted."""
    if not rows:
        return 0
    async with get_db() as db:
        await db.executemany(
            """INSERT INTO wind_observations 
               (analysis_id, source, station_id, timestamp, wind_speed_ms, wind_gust_ms, wind_dir_deg, height_m, extra_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    analysis_id, r["source"], r["station_id"], r["timestamp"],
                    r.get("wind_speed_ms"), r.get("wind_gust_ms"), r.get("wind_dir_deg"),
                    r.get("height_m", 10), json.dumps(r.get("extra")),
                )
                for r in rows
            ],
        )
        await db.commit()
        return len(rows)


async def save_model_timeseries(analysis_id: int, source: str, rows: list[dict]) -> int:
    if not rows:
        return 0
    async with get_db() as db:
        await db.executemany(
            """INSERT INTO model_timeseries
               (analysis_id, source, timestamp, wind_speed_10m_ms, wind_speed_100m_ms, 
                wind_gust_10m_ms, wind_dir_10m_deg, extra_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    analysis_id, source, r["timestamp"],
                    r.get("wind_speed_10m_ms"), r.get("wind_speed_100m_ms"),
                    r.get("wind_gust_10m_ms"), r.get("wind_dir_10m_deg"),
                    json.dumps({k: v for k, v in r.items() if k not in {
                        "timestamp", "wind_speed_10m_ms", "wind_speed_100m_ms",
                        "wind_gust_10m_ms", "wind_dir_10m_deg",
                    }}),
                )
                for r in rows
            ],
        )
        await db.commit()
        return len(rows)


async def save_grid_points(analysis_id: int, model: str, rows: list[dict]) -> int:
    if not rows:
        return 0
    async with get_db() as db:
        await db.executemany(
            """INSERT INTO spatial_grid
               (analysis_id, model, timestamp, lat, lon, wind_speed_10m_ms, wind_gust_10m_ms, wind_dir_10m_deg)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    analysis_id, model, r["timestamp"],
                    r["lat"], r["lon"],
                    r.get("wind_speed_10m_ms"), r.get("wind_gust_10m_ms"), r.get("wind_dir_10m_deg"),
                )
                for r in rows
            ],
        )
        await db.commit()
        return len(rows)


# ── HTTP Cache ──

async def get_cached_response(cache_key: str) -> Optional[str]:
    async with get_db() as db:
        rows = await db.execute_fetchall(
            """SELECT body FROM http_cache 
               WHERE cache_key=? 
               AND datetime(fetched_at, '+' || ttl_hours || ' hours') > datetime('now')""",
            (cache_key,),
        )
        if rows:
            return rows[0][0]
        return None


async def set_cached_response(cache_key: str, url: str, status_code: int, body: str, ttl_hours: int = 24) -> None:
    async with get_db() as db:
        await db.execute(
            """INSERT OR REPLACE INTO http_cache (cache_key, url, status_code, body, ttl_hours)
               VALUES (?, ?, ?, ?, ?)""",
            (cache_key, url, status_code, body, ttl_hours),
        )
        await db.commit()
