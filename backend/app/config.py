"""Configuration for SafePath: place name, time-of-day weights, and paths."""

from __future__ import annotations

import re
from datetime import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = PROJECT_ROOT / "frontend"
CACHE_DIR = PROJECT_ROOT / "data" / "cache"

DEFAULT_PLACE = "Indiranagar, Bengaluru, India"

WALK_SPEED_MPS = 1.3
BUFFER_METERS = 30.0
DEFAULT_ALPHA = 3.0
MAX_DETOUR_RATIO = 1.6
MAX_SNAP_DISTANCE_M = 1500.0

# Time-of-day weights for edge safety components (each sums to 1.0)
TIME_WEIGHTS: dict[str, dict[str, float]] = {
    "daytime": {
        "light": 0.10,
        "open_poi": 0.15,
        "road_class": 0.35,
        "service_proximity": 0.15,
        "transit": 0.25,
    },
    "evening": {
        "light": 0.25,
        "open_poi": 0.25,
        "road_class": 0.20,
        "service_proximity": 0.15,
        "transit": 0.15,
    },
    "night": {
        "light": 0.35,
        "open_poi": 0.30,
        "road_class": 0.15,
        "service_proximity": 0.15,
        "transit": 0.05,
    },
}


def place_to_cache_path(place: str, cache_dir: Path = CACHE_DIR) -> Path:
    """Return the pickle cache path for a given place string."""
    slug = re.sub(r"[^a-z0-9]+", "_", place.lower()).strip("_")
    return cache_dir / f"{slug}.pkl"


def parse_time_str(time_str: str) -> time:
    """Parse an HH:MM string into a datetime.time object."""
    parts = time_str.strip().split(":")
    if len(parts) != 2:
        raise ValueError(f"Invalid time format '{time_str}'. Expected HH:MM.")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"Time out of range '{time_str}'. Expected 00:00-23:59.")
    return time(hour=hour, minute=minute)


def get_time_period(time_str: str) -> str:
    """Classify HH:MM into 'daytime' (06-18), 'evening' (18-21), or 'night' (21-06)."""
    t = parse_time_str(time_str)
    if 6 <= t.hour < 18:
        return "daytime"
    if 18 <= t.hour < 21:
        return "evening"
    return "night"
