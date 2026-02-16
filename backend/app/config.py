"""Application configuration — Pydantic Settings with env/dotenv support."""

from __future__ import annotations

from pathlib import Path
from pydantic_settings import BaseSettings
from pydantic import Field


ROOT_DIR = Path(__file__).resolve().parent.parent.parent  # repo root


class Settings(BaseSettings):
    """All tunables live here. Override via environment variables or .env file."""

    # ── Server ──
    host: str = "0.0.0.0"
    port: int = 8000
    debug: bool = False
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:3000"]

    # ── Paths ──
    data_dir: Path = Field(default_factory=lambda: ROOT_DIR / "data")
    output_dir: Path = Field(default_factory=lambda: ROOT_DIR / "output")
    db_path: Path = Field(default_factory=lambda: ROOT_DIR / "data" / "wind_cache.db")

    # ── Default analysis parameters ──
    default_height_m: float = 11.0
    target_height_m: float = 20.0
    surface_roughness_z0: float = 0.1  # suburban
    search_radius_km: float = 30.0
    timezone: str = "Europe/Madrid"

    # ── Grid parameters ──
    grid_step_deg: float = 0.05  # ~5.5 km
    grid_lat_pad: float = 0.23  # ±0.23° around target
    grid_lon_pad: float = 0.40  # ±0.40° around target

    # ── External API config ──
    open_meteo_timeout: int = 30
    open_meteo_batch_delay: float = 0.1
    metar_timeout: int = 30
    meteoclimatic_timeout: int = 60
    nominatim_delay: float = 1.1  # respect rate limit
    user_agent: str = "WindScout/1.0 (research)"

    # ── Scheduler (live mode) ──
    live_refresh_minutes: int = 10

    model_config = {"env_prefix": "WINDSCOUT_", "env_file": ".env", "env_file_encoding": "utf-8"}


# Singleton — import this everywhere
settings = Settings()
settings.data_dir.mkdir(parents=True, exist_ok=True)
settings.output_dir.mkdir(parents=True, exist_ok=True)
