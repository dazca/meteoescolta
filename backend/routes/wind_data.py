"""API routes — wind data endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

router = APIRouter(prefix="/api", tags=["wind-data"])

# Reference to in-memory cache (shared with analysis routes)
from backend.routes.analysis import _analysis_cache


@router.get("/timeseries/{analysis_id}")
async def get_timeseries(
    analysis_id: str,
    sources: str | None = Query(None, description="Comma-separated source filter"),
    height: int = Query(11, description="Height in meters (10, 11, 15, 20)"),
):
    """Return time-series data for an analysis, optionally filtered by source."""
    if analysis_id not in _analysis_cache:
        raise HTTPException(status_code=404, detail="Analysis not found")

    ts_data = _analysis_cache[analysis_id].get("timeseries", {})

    if sources:
        source_list = [s.strip() for s in sources.split(",")]
        ts_data = {k: v for k, v in ts_data.items() if k in source_list}

    return {"analysis_id": analysis_id, "height_m": height, "timeseries": ts_data}


@router.get("/top-winds/{analysis_id}")
async def get_top_winds(analysis_id: str):
    """Return peak wind summary for all sources."""
    if analysis_id not in _analysis_cache:
        raise HTTPException(status_code=404, detail="Analysis not found")
    return _analysis_cache[analysis_id].get("top_winds", [])


@router.get("/stations/{analysis_id}")
async def get_stations(analysis_id: str):
    """Return station catalog with metadata and reliability scores."""
    if analysis_id not in _analysis_cache:
        raise HTTPException(status_code=404, detail="Analysis not found")
    return _analysis_cache[analysis_id].get("stations", [])
