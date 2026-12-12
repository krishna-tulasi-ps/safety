"""Per-edge safety scoring based on environmental features and time of day."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

import networkx as nx

from app.config import TIME_WEIGHTS, get_time_period, parse_time_str

try:
    from humanized_opening_hours import OHParser  # type: ignore
except Exception:  # pragma: no cover
    OHParser = None

_SIMPLE_RANGE_RE = re.compile(r"(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})")
_DAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]


def _day_matches(rule_prefix: str, weekday_idx: int) -> bool:
    """Check if an OSM weekday prefix like 'Mo-Fr' or 'Sa,Su' matches weekday_idx (0=Mo)."""
    if not rule_prefix.strip():
        return True
    found_any_day = False
    for token in re.split(r"[,\s]+", rule_prefix.strip()):
        if "-" in token:
            parts = token.split("-", 1)
            if parts[0] in _DAYS and parts[1] in _DAYS:
                found_any_day = True
                i0, i1 = _DAYS.index(parts[0]), _DAYS.index(parts[1])
                if i0 <= i1 and i0 <= weekday_idx <= i1:
                    return True
                if i0 > i1 and (weekday_idx >= i0 or weekday_idx <= i1):
                    return True
        elif token in _DAYS:
            found_any_day = True
            if _DAYS.index(token) == weekday_idx:
                return True
    return not found_any_day


def is_poi_open(opening_hours_str: str | None, query_dt: datetime) -> float:
    """Return 1.0 if open, 0.0 if closed, or 0.5 if opening_hours is missing/unparseable."""
    if not opening_hours_str or not str(opening_hours_str).strip():
        return 0.5

    raw = str(opening_hours_str).strip()
    if raw == "24/7":
        return 1.0
    if raw.lower() in {"off", "closed"}:
        return 0.0

    if OHParser is not None:
        try:
            parser = OHParser(raw)
            return 1.0 if parser.is_open(query_dt) else 0.0
        except Exception:
            pass

    # Pure-Python OSM opening_hours parser for common rules (e.g. "Mo-Su 09:00-22:00")
    now_min = query_dt.hour * 60 + query_dt.minute
    weekday_idx = query_dt.weekday()
    matched_any_rule = False

    for rule in raw.split(";"):
        rule = rule.strip()
        if not rule:
            continue
        match = _SIMPLE_RANGE_RE.search(rule)
        if not match:
            continue
        matched_any_rule = True
        prefix = rule[: match.start()].strip()
        if not _day_matches(prefix, weekday_idx):
            continue
        sh, sm, eh, em = map(int, match.groups())
        start_min = sh * 60 + sm
        end_min = eh * 60 + em
        if end_min <= start_min:
            if now_min >= start_min or now_min <= end_min:
                return 1.0
        elif start_min <= now_min <= end_min:
            return 1.0

    return 0.0 if matched_any_rule else 0.5


def compute_edge_safety(
    edge_data: dict[str, Any],
    time_str: str,
    weights: dict[str, float] | None = None,
) -> dict[str, float]:
    """Compute normalized 0-1 environmental safety score and sub-scores for one edge."""
    t = parse_time_str(time_str)
    query_dt = datetime(2026, 12, 12, t.hour, t.minute)
    period = get_time_period(time_str)
    w = weights or TIME_WEIGHTS[period]

    # 1. Lighting score (0-1)
    lamp_density = float(edge_data.get("lamp_density", 0.0))
    lamp_norm = min(max(lamp_density, 0.0) / 4.0, 1.0)
    lit_tag = int(edge_data.get("lit_tag", -1))

    if lit_tag == 1:
        light_score = max(lamp_norm, 0.75)
    elif lit_tag == 0:
        light_score = min(lamp_norm, 0.25)
    else:
        light_score = 0.65 * lamp_norm + 0.35 * 0.40

    # 2. Open POIs score (0-1)
    poi_hours = edge_data.get("poi_hours", [])
    open_poi_count = sum(is_poi_open(oh, query_dt) for oh in poi_hours)
    open_poi_score = min(open_poi_count / 3.0, 1.0)

    # 3. Road class, service proximity, transit proximity (0-1)
    road_class_score = float(edge_data.get("road_class_score", 0.5))
    service_proximity = float(edge_data.get("service_proximity", 0.25))
    transit_proximity = float(edge_data.get("transit_proximity", 0.25))

    safety = (
        w["light"] * light_score
        + w["open_poi"] * open_poi_score
        + w["road_class"] * road_class_score
        + w["service_proximity"] * service_proximity
        + w["transit"] * transit_proximity
    )
    safety = min(max(safety, 0.0), 1.0)

    return {
        "safety": round(safety, 4),
        "light_score": round(light_score, 4),
        "open_poi_score": round(open_poi_score, 4),
        "open_poi_count": round(open_poi_count, 2),
        "road_class_score": round(road_class_score, 4),
        "service_proximity": round(service_proximity, 4),
        "transit_proximity": round(transit_proximity, 4),
    }


def score_graph(G: nx.MultiDiGraph, time_str: str) -> nx.MultiDiGraph:
    """Recompute and attach per-edge safety scores on `G` for `time_str`."""
    for _, _, _, data in G.edges(keys=True, data=True):
        scores = compute_edge_safety(data, time_str)
        data["safety"] = scores["safety"]
        data["open_poi_count"] = scores["open_poi_count"]
        data["light_score"] = scores["light_score"]
    G.graph["scored_time"] = time_str
    return G
