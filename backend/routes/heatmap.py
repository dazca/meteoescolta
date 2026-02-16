"""API routes — heatmap spatial grid endpoints (lazy-loaded per frame)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

router = APIRouter(prefix="/api", tags=["heatmap"])

from backend.routes.analysis import _analysis_cache


@router.get("/heatmap/{analysis_id}/models")
async def list_heatmap_models(analysis_id: str):
    """List available heatmap models and their timestamp count."""
    if analysis_id not in _analysis_cache:
        raise HTTPException(status_code=404, detail="Analysis not found")

    models = _analysis_cache[analysis_id].get("heatmap_models", {})
    summary = {}
    for model_key, frames in models.items():
        timestamps = sorted(frames.keys())
        summary[model_key] = {
            "n_frames": len(frames),
            "first_ts": timestamps[0] if timestamps else None,
            "last_ts": timestamps[-1] if timestamps else None,
            "n_points": len(list(frames.values())[0]) if frames else 0,
        }
    return summary


@router.get("/heatmap/{analysis_id}/frame")
async def get_heatmap_frame(
    analysis_id: str,
    model: str = Query(..., description="Model key (e.g., arome_hd, icon_d2)"),
    timestamp: str = Query(..., description="ISO timestamp for the frame"),
):
    """Return a single heatmap frame — list of {lat, lon, g10, g11, s10, ...}."""
    if analysis_id not in _analysis_cache:
        raise HTTPException(status_code=404, detail="Analysis not found")

    models = _analysis_cache[analysis_id].get("heatmap_models", {})
    if model not in models:
        raise HTTPException(status_code=404, detail=f"Model '{model}' not found")

    frames = models[model]
    if timestamp not in frames:
        # Try closest match
        available = sorted(frames.keys())
        raise HTTPException(
            status_code=404,
            detail=f"Timestamp '{timestamp}' not found. Available: {available[:5]}...",
        )

    return {"model": model, "timestamp": timestamp, "points": frames[timestamp]}


@router.get("/heatmap/{analysis_id}/timestamps")
async def get_heatmap_timestamps(
    analysis_id: str,
    model: str = Query(..., description="Model key"),
):
    """Return ordered list of timestamps for a given model."""
    if analysis_id not in _analysis_cache:
        raise HTTPException(status_code=404, detail="Analysis not found")

    models = _analysis_cache[analysis_id].get("heatmap_models", {})
    if model not in models:
        raise HTTPException(status_code=404, detail=f"Model '{model}' not found")

    return sorted(models[model].keys())
