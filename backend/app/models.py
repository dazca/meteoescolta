"""Pydantic models (schemas) shared across the application."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


# ── Enums ──

class SourceType(str, Enum):
    METAR = "METAR"
    XEMA = "XEMA"
    METEOCLIMATIC = "Meteoclimatic"
    SYNOP = "SYNOP"
    MODEL = "Model"
    HIRES = "HiRes"


class AnalysisStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


# ── Request / Response schemas ──

class AnalysisRequest(BaseModel):
    lat: float = Field(..., ge=-90, le=90, description="Target latitude")
    lon: float = Field(..., ge=-180, le=180, description="Target longitude")
    date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$", description="Analysis date YYYY-MM-DD")
    radius_km: float = Field(default=30.0, ge=1, le=200)
    target_height_m: float = Field(default=11.0, description="Target height in meters")
    include_grid: bool = Field(default=True, description="Include spatial grid (heatmap data)")
    label: str = Field(default="", description="Optional human-readable label for this analysis")


class AnalysisResponse(BaseModel):
    analysis_id: str
    lat: float
    lon: float
    date: str
    status: str = "completed"
    label: str = ""
    station_count: int = 0
    source_count: int = 0


class StationInfo(BaseModel):
    id: str
    source_type: SourceType
    name: str
    lat: float
    lon: float
    elevation_m: Optional[float] = None
    anemometer_height_m: float = 10.0
    distance_km: float
    has_data: bool = False
    reliability: Optional[float] = None
    reliability_detail: Optional[dict] = None


class WindObservation(BaseModel):
    timestamp: datetime
    source: str
    station_id: str
    wind_speed_ms: Optional[float] = None
    wind_gust_ms: Optional[float] = None
    wind_dir_deg: Optional[float] = None
    height_m: float = 10.0


class TimeSeriesPoint(BaseModel):
    timestamp: str  # ISO
    s10: Optional[float] = None  # sustained 10m km/h
    s11: Optional[float] = None
    s15: Optional[float] = None
    s20: Optional[float] = None
    g10: Optional[float] = None  # gust 10m km/h
    g11: Optional[float] = None
    g15: Optional[float] = None
    g20: Optional[float] = None
    dir: Optional[float] = None  # degrees


class TimeSeriesResponse(BaseModel):
    source: str
    label: str
    source_type: SourceType
    data: list[TimeSeriesPoint]


class HeatmapFrame(BaseModel):
    timestamp: str
    points: list[tuple[float, float, float]]  # lat, lon, value (km/h)


class HeatmapResponse(BaseModel):
    model: str
    label: str
    height: int
    frames: list[HeatmapFrame]


class ReliabilityScore(BaseModel):
    station_id: str
    total: float
    distance: float
    sensor_height: float
    terrain: float
    completeness: float
    freshness: float


class TafGroup(BaseModel):
    change_type: str  # BASE, FM, TEMPO, BECMG
    wind_dir_deg: Optional[int] = None
    wind_speed_kt: int
    wind_speed_kmh: float
    wind_gust_kt: Optional[int] = None
    wind_gust_kmh: Optional[float] = None
    raw: str


class TafVerification(BaseModel):
    icao: str
    name: str
    taf_max_sustained_kmh: float
    taf_max_gust_kmh: Optional[float]
    metar_max_sustained_kmh: float
    metar_max_gust_kmh: Optional[float]
    sustained_bias_kmh: float
    gust_bias_kmh: Optional[float]
    groups: list[TafGroup]


class ExportFormat(str, Enum):
    CSV = "csv"
    XLSX = "xlsx"
    JSON = "json"
