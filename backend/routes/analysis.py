"""API routes — analysis endpoint (POST /api/analysis)."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException

from backend.app.models import AnalysisRequest, AnalysisResponse
from backend.app.orchestrator import run_analysis

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["analysis"])

# In-memory analysis cache (production: use DB or Redis)
_analysis_cache: dict[str, dict[str, Any]] = {}


@router.post("/analysis", response_model=AnalysisResponse)
async def create_analysis(req: AnalysisRequest):
    """Run a wind analysis for the given location and date."""
    cache_key = f"{req.lat:.4f}_{req.lon:.4f}_{req.date}"
    if cache_key in _analysis_cache:
        cached = _analysis_cache[cache_key]
        return AnalysisResponse(
            analysis_id=cache_key,
            status=cached.get("status", "completed"),
            lat=req.lat,
            lon=req.lon,
            date=req.date,
            station_count=len(cached.get("stations", [])),
            source_count=len(cached.get("sources", {})),
        )

    try:
        result = await run_analysis(
            lat=req.lat,
            lon=req.lon,
            date=req.date,
            target_height_m=req.target_height_m,
            include_grid=req.include_grid,
        )
        _analysis_cache[cache_key] = result
        return AnalysisResponse(
            analysis_id=cache_key,
            status=result.get("status", "completed"),
            lat=req.lat,
            lon=req.lon,
            date=req.date,
            station_count=len(result.get("stations", [])),
            source_count=len(result.get("sources", {})),
        )
    except Exception as e:
        logger.exception(f"Analysis failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/analysis/{analysis_id}")
async def get_analysis(analysis_id: str):
    """Retrieve a completed analysis result."""
    if analysis_id not in _analysis_cache:
        raise HTTPException(status_code=404, detail="Analysis not found")
    return _analysis_cache[analysis_id]
