"""WindScout — FastAPI application entry point."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend.app.config import settings
from backend.app.db import init_db

logger = logging.getLogger("windscout")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup / shutdown lifecycle."""
    # ── Startup ──
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(levelname)-7s  %(name)s  %(message)s",
        datefmt="%H:%M:%S",
    )
    logger.info("WindScout starting...")

    # Ensure data directories exist
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.output_dir.mkdir(parents=True, exist_ok=True)

    # Initialize SQLite database
    init_db()
    logger.info(f"Database ready: {settings.db_path}")

    yield

    # ── Shutdown ──
    logger.info("WindScout shutting down.")


app = FastAPI(
    title="WindScout",
    description="Wind event analysis API — multi-source weather data aggregation and visualization",
    version="0.1.0",
    lifespan=lifespan,
)

# ── CORS ──
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── API routes ──
from backend.routes.analysis import router as analysis_router
from backend.routes.export import router as export_router
from backend.routes.heatmap import router as heatmap_router
from backend.routes.statistics import router as statistics_router
from backend.routes.wind_data import router as wind_data_router

app.include_router(analysis_router)
app.include_router(wind_data_router)
app.include_router(heatmap_router)
app.include_router(export_router)
app.include_router(statistics_router)


# ── Health check ──
@app.get("/health")
async def health():
    return {"status": "ok", "version": "0.1.0"}


# ── Serve frontend (production) ──
frontend_dist = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if frontend_dist.exists():
    app.mount("/", StaticFiles(directory=str(frontend_dist), html=True), name="frontend")
