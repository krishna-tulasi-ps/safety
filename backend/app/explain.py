"""Deterministic, template-based comparison explanation between Fastest and Safest routes."""

from __future__ import annotations

from typing import Any

from app.config import get_time_period


def explain_routes(
    fastest: dict[str, Any],
    safest: dict[str, Any],
    time_str: str,
) -> tuple[str, dict[str, Any]]:
    """Generate a plain-English comparison and structured comparison metrics."""
    extra_time_min = round(safest["time_min"] - fastest["time_min"], 1)
    extra_dist_m = round(safest["distance_m"] - fastest["distance_m"], 0)
    safety_gain = round(safest["safety_score"] - fastest["safety_score"], 1)

    fast_lamps = fastest["metrics"]["avg_lamp_density"]
    safe_lamps = safest["metrics"]["avg_lamp_density"]
    if fast_lamps > 0.05:
        lighting_ratio = round(safe_lamps / fast_lamps, 1)
    elif safe_lamps > 0.05:
        lighting_ratio = 3.0
    else:
        lighting_ratio = 1.0

    open_pois = int(round(safest["metrics"]["total_open_pois"]))
    min_service_m = safest["metrics"].get("min_service_distance_m")

    # Build concise phrases
    if extra_time_min >= 0.5:
        time_phrase = f"+{extra_time_min:g} min"
    else:
        time_phrase = "same travel time"

    if lighting_ratio >= 1.3:
        light_phrase = f"{lighting_ratio:g}x better lit"
    elif safe_lamps >= 2.0:
        light_phrase = "well lit"
    else:
        light_phrase = "similarly lit"

    poi_phrase = f"{open_pois} open shop{'s' if open_pois != 1 else ''}/amenities en route"
    service_phrase = (
        f"nearest police/hospital {int(round(min_service_m))} m away"
        if min_service_m is not None
        else "emergency services nearby"
    )

    period = get_time_period(time_str)
    if safety_gain >= 5.0:
        verdict = f"Recommended for {period} travel."
    elif abs(safety_gain) < 2.0 and extra_time_min < 0.5:
        verdict = "Fastest route is already your safest option."
    else:
        verdict = f"Modest safety improvement for {period} travel."

    explanation = (
        f"Safest route: {time_phrase}, {light_phrase}, {poi_phrase}, "
        f"{service_phrase}. {verdict}"
    )

    comparison = {
        "extra_time_min": extra_time_min,
        "extra_distance_m": extra_dist_m,
        "safety_gain": safety_gain,
        "lighting_ratio": lighting_ratio,
        "safest_open_pois": open_pois,
        "safest_min_service_m": min_service_m,
        "verdict": verdict,
    }
    return explanation, comparison
