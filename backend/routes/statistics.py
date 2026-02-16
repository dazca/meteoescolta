"""API routes — statistics, wind rose, methodology."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api", tags=["statistics"])

from backend.routes.analysis import _analysis_cache


@router.get("/stats/{analysis_id}")
async def get_statistics(analysis_id: str):
    """Return computed statistics: Weibull, wind rose, gust analysis, etc."""
    if analysis_id not in _analysis_cache:
        raise HTTPException(status_code=404, detail="Analysis not found")

    data = _analysis_cache[analysis_id]
    return {
        "weibull": data.get("weibull"),
        "gust_analysis": data.get("gust_analysis"),
        "height_profile": data.get("height_profile"),
        "source_heatmap": data.get("source_heatmap"),
        "source_statistics": data.get("source_statistics"),
        "model_comparison": data.get("model_comparison"),
        "wind_rose_ensemble": data.get("wind_rose_ensemble"),
        "wind_rose": data.get("wind_rose"),
    }


@router.get("/methodology/{analysis_id}")
async def get_methodology(analysis_id: str):
    """Return methodology and data source information."""
    if analysis_id not in _analysis_cache:
        raise HTTPException(status_code=404, detail="Analysis not found")

    data = _analysis_cache[analysis_id]
    return data.get("methodology", {})
