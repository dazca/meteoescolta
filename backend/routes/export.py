"""API routes — CSV / Excel export."""

from __future__ import annotations

import io
from datetime import datetime

import pandas as pd
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

router = APIRouter(prefix="/api", tags=["export"])

from backend.routes.analysis import _analysis_cache


@router.get("/export/{analysis_id}")
async def export_data(
    analysis_id: str,
    fmt: str = Query("csv", description="Format: csv or xlsx"),
):
    """Export analysis data as CSV or Excel."""
    if analysis_id not in _analysis_cache:
        raise HTTPException(status_code=404, detail="Analysis not found")

    result = _analysis_cache[analysis_id]
    ts_data = result.get("timeseries", {})

    # Flatten timeseries into a DataFrame
    rows = []
    for source, series in ts_data.items():
        times = series.get("times", [])
        for i, t in enumerate(times):
            row = {"source": source, "timestamp": t}
            for key in ["s10", "s11", "s15", "s20", "g10", "g11", "g15", "g20", "dir"]:
                vals = series.get(key, [])
                row[key] = vals[i] if i < len(vals) else None
            rows.append(row)

    df = pd.DataFrame(rows)
    df = df.sort_values(["source", "timestamp"]).reset_index(drop=True)

    date_str = result.get("date", datetime.now().strftime("%Y-%m-%d"))

    if fmt == "xlsx":
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as writer:
            df.to_excel(writer, sheet_name="All_Sources", index=False)
            for source in df["source"].unique():
                sheet = source[:31]
                df[df["source"] == source].to_excel(writer, sheet_name=sheet, index=False)
            # Top winds
            tw = result.get("top_winds", [])
            if tw:
                pd.DataFrame(tw).to_excel(writer, sheet_name="Top_Winds", index=False)
        buf.seek(0)
        filename = f"wind_data_{date_str}.xlsx"
        return StreamingResponse(
            buf,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename={filename}"},
        )

    # Default: CSV
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    buf.seek(0)
    filename = f"wind_data_{date_str}.csv"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )
