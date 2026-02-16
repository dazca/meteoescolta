"""TAF parsing & verification against METAR observations."""

from __future__ import annotations

import re
from typing import Optional

import pandas as pd


def parse_taf_wind_groups(taf_text: str, target_date_str: str = "") -> list[dict]:
    """
    Parse TAF text to extract wind forecast groups.

    Returns list of dicts:
        {change_type, wind_dir_deg, wind_speed_kt, wind_speed_kmh,
         wind_gust_kt, wind_gust_kmh, raw_match}
    """
    groups = []
    lines = taf_text.replace("\n", " ").replace("\r", " ")

    # Split into individual TAF blocks
    taf_blocks = re.split(r"(?=TAF\s)", lines)

    for block in taf_blocks:
        if "TAF" not in block:
            continue

        # Check validity period exists
        validity = re.search(r"(\d{2})(\d{2})/(\d{2})(\d{2})", block)
        if not validity:
            continue

        # Split into change groups (FM, TEMPO, BECMG)
        segments = re.split(r"(FM\d{6}|TEMPO\s+\d{4}/\d{4}|BECMG\s+\d{4}/\d{4})", block)

        current_type = "BASE"
        for seg in segments:
            seg = seg.strip()
            if not seg:
                continue

            if seg.startswith("FM"):
                current_type = "FM"
                continue
            elif seg.startswith("TEMPO"):
                current_type = "TEMPO"
                continue
            elif seg.startswith("BECMG"):
                current_type = "BECMG"
                continue

            # Parse wind: dddff(Gff)KT
            for wm in re.finditer(r"(\d{3}|VRB)(\d{2,3})(G(\d{2,3}))?KT", seg):
                direction = wm.group(1)
                speed_kt = int(wm.group(2))
                gust_kt = int(wm.group(4)) if wm.group(4) else None

                groups.append({
                    "change_type": current_type,
                    "wind_dir_deg": int(direction) if direction != "VRB" else None,
                    "wind_speed_kt": speed_kt,
                    "wind_speed_kmh": round(speed_kt * 1.852, 1),
                    "wind_gust_kt": gust_kt,
                    "wind_gust_kmh": round(gust_kt * 1.852, 1) if gust_kt else None,
                    "raw_match": wm.group(0),
                })

    return groups


def compute_taf_verification(
    taf_groups: list[dict],
    metar_df: Optional[pd.DataFrame],
) -> Optional[dict]:
    """
    Compare TAF wind groups against actual METAR observations.

    Returns verification metrics dict or None if insufficient data.
    """
    if not taf_groups or metar_df is None or len(metar_df) == 0:
        return None

    taf_max_sustained_kt = max((g["wind_speed_kt"] for g in taf_groups), default=0)
    taf_max_gust_kt = max(
        (g["wind_gust_kt"] for g in taf_groups if g["wind_gust_kt"]),
        default=0,
    )

    metar_max_sustained_kmh = (
        metar_df["wind_speed_kmh"].max() if "wind_speed_kmh" in metar_df.columns else 0
    )
    metar_max_gust_kmh = (
        metar_df["wind_gust_kmh"].max() if "wind_gust_kmh" in metar_df.columns else 0
    )

    taf_max_sustained_kmh = taf_max_sustained_kt * 1.852
    taf_max_gust_kmh = taf_max_gust_kt * 1.852

    return {
        "taf_max_sustained_kt": taf_max_sustained_kt,
        "taf_max_sustained_kmh": round(taf_max_sustained_kmh, 1),
        "taf_max_gust_kt": taf_max_gust_kt,
        "taf_max_gust_kmh": round(taf_max_gust_kmh, 1),
        "metar_max_sustained_kmh": round(float(metar_max_sustained_kmh), 1),
        "metar_max_gust_kmh": round(float(metar_max_gust_kmh), 1) if pd.notna(metar_max_gust_kmh) else None,
        "sustained_bias_kmh": round(taf_max_sustained_kmh - float(metar_max_sustained_kmh), 1),
        "gust_bias_kmh": (
            round(taf_max_gust_kmh - float(metar_max_gust_kmh), 1)
            if pd.notna(metar_max_gust_kmh) and taf_max_gust_kt
            else None
        ),
        "n_taf_groups": len(taf_groups),
        "n_metar_obs": len(metar_df),
    }
