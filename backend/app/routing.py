"""Custom-cost routing (Fastest vs Safest) on the scored street graph."""

from __future__ import annotations

import math
from typing import Any

import networkx as nx

from app.config import (
    DEFAULT_ALPHA,
    MAX_DETOUR_RATIO,
    MAX_SNAP_DISTANCE_M,
    WALK_SPEED_MPS,
)
from app.explain import explain_routes
from app.safety import score_graph


class OutOfBoundsError(ValueError):
    """Raised when a query coordinate is outside the covered neighborhood."""


class RouteNotFoundError(ValueError):
    """Raised when no walking path exists between origin and destination."""


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in meters between two WGS84 points."""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def snap_to_node(
    G: nx.MultiDiGraph,
    lat: float,
    lon: float,
    max_dist_m: float = MAX_SNAP_DISTANCE_M,
) -> tuple[Any, float]:
    """Find the nearest graph node to (lat, lon) or raise OutOfBoundsError."""
    best_node = None
    best_dist = float("inf")
    for node_id, data in G.nodes(data=True):
        d = _haversine_m(lat, lon, float(data["y"]), float(data["x"]))
        if d < best_dist:
            best_dist = d
            best_node = node_id

    if best_node is None or best_dist > max_dist_m:
        place = G.graph.get("place", "the covered area")
        bbox = G.graph.get("bbox", {})
        raise OutOfBoundsError(
            f"Point ({lat:.4f}, {lon:.4f}) is {best_dist:.0f} m outside {place}. "
            f"Covered bounds: lat [{bbox.get('min_lat', 0):.4f}, {bbox.get('max_lat', 0):.4f}], "
            f"lon [{bbox.get('min_lon', 0):.4f}, {bbox.get('max_lon', 0):.4f}]."
        )
    return best_node, best_dist


def _edge_cost_fastest(edge_attrs: dict[str, Any]) -> float:
    return float(edge_attrs.get("length", 1.0))


def _edge_cost_safest(edge_attrs: dict[str, Any], alpha: float) -> float:
    length = float(edge_attrs.get("length", 1.0))
    safety = float(edge_attrs.get("safety", 0.5))
    return length * (1.0 + alpha * (1.0 - safety))


def _best_parallel_edge(
    G: nx.MultiDiGraph, u: Any, v: Any, alpha: float | None
) -> dict[str, Any]:
    """Select the parallel edge between u and v minimizing fastest or safest cost."""
    edges_dict = G.get_edge_data(u, v)
    best_attrs = None
    best_cost = float("inf")
    for attrs in edges_dict.values():
        cost = _edge_cost_fastest(attrs) if alpha is None else _edge_cost_safest(attrs, alpha)
        if cost < best_cost:
            best_cost = cost
            best_attrs = attrs
    return best_attrs  # type: ignore[return-value]


def _summarize_path(
    G: nx.MultiDiGraph, node_path: list[Any], alpha: float | None
) -> dict[str, Any]:
    """Extract geometry, time, distance, safety score, segments, and metrics for a path."""
    segments: list[dict[str, Any]] = []
    full_coords: list[list[float]] = []

    total_length = 0.0
    weighted_safety_sum = 0.0
    weighted_lamp_sum = 0.0
    total_open_pois = 0.0
    min_service_dist = float("inf")
    weighted_road_sum = 0.0

    for u, v in zip(node_path[:-1], node_path[1:]):
        attrs = _best_parallel_edge(G, u, v, alpha)
        seg_len = float(attrs.get("length", 1.0))
        seg_safety = float(attrs.get("safety", 0.5))
        seg_lamps = float(attrs.get("lamp_density", 0.0))
        seg_pois = float(attrs.get("open_poi_count", 0.0))
        seg_service = float(attrs.get("service_distance_m", 1500.0))
        seg_road = float(attrs.get("road_class_score", 0.5))
        seg_name = str(attrs.get("street_name", "Unnamed street"))
        coords = attrs.get(
            "coords_latlon",
            [
                [float(G.nodes[u]["y"]), float(G.nodes[u]["x"])],
                [float(G.nodes[v]["y"]), float(G.nodes[v]["x"])],
            ],
        )

        # Ensure polyline direction matches u -> v
        u_coord = [float(G.nodes[u]["y"]), float(G.nodes[u]["x"])]
        if coords and _haversine_m(u_coord[0], u_coord[1], coords[0][0], coords[0][1]) > _haversine_m(
            u_coord[0], u_coord[1], coords[-1][0], coords[-1][1]
        ):
            coords = list(reversed(coords))

        if not full_coords:
            full_coords.extend(coords)
        else:
            full_coords.extend(coords[1:])

        total_length += seg_len
        weighted_safety_sum += seg_safety * seg_len
        weighted_lamp_sum += seg_lamps * seg_len
        total_open_pois += seg_pois
        min_service_dist = min(min_service_dist, seg_service)
        weighted_road_sum += seg_road * seg_len

        mid_idx = len(coords) // 2
        segments.append(
            {
                "name": seg_name,
                "coords": coords,
                "midpoint": coords[mid_idx],
                "length_m": round(seg_len, 1),
                "safety": round(seg_safety, 3),
                "lamp_density": round(seg_lamps, 2),
                "open_poi_count": round(seg_pois, 1),
            }
        )

    avg_safety = (weighted_safety_sum / total_length) if total_length > 0 else 0.5
    avg_lamp_density = (weighted_lamp_sum / total_length) if total_length > 0 else 0.0
    avg_road_class = (weighted_road_sum / total_length) if total_length > 0 else 0.5
    time_min = total_length / WALK_SPEED_MPS / 60.0

    weakest = min(segments, key=lambda s: s["safety"]) if segments else None

    return {
        "geometry": {
            "type": "LineString",
            "coordinates": [[lon, lat] for lat, lon in full_coords],
        },
        "coords_latlon": full_coords,
        "time_min": round(time_min, 1),
        "distance_m": round(total_length, 1),
        "safety_score": round(avg_safety * 100.0, 1),
        "segments": segments,
        "weakest_segment": weakest,
        "metrics": {
            "avg_lamp_density": round(avg_lamp_density, 2),
            "total_open_pois": round(total_open_pois, 1),
            "min_service_distance_m": round(min_service_dist, 1)
            if math.isfinite(min_service_dist)
            else None,
            "avg_road_class": round(avg_road_class, 2),
        },
    }


def compute_routes(
    G: nx.MultiDiGraph,
    origin: tuple[float, float],
    destination: tuple[float, float],
    time_str: str,
    alpha: float = DEFAULT_ALPHA,
) -> dict[str, Any]:
    """Compute Fastest and Safest routes between origin and destination at time_str."""
    score_graph(G, time_str)

    orig_node, orig_snap_m = snap_to_node(G, origin[0], origin[1])
    dest_node, dest_snap_m = snap_to_node(G, destination[0], destination[1])

    def weight_fastest(u: Any, v: Any, d: dict[Any, dict[str, Any]]) -> float:
        return min(_edge_cost_fastest(attrs) for attrs in d.values())

    def weight_safest(u: Any, v: Any, d: dict[Any, dict[str, Any]]) -> float:
        return min(_edge_cost_safest(attrs, alpha) for attrs in d.values())

    try:
        fastest_nodes = nx.shortest_path(G, orig_node, dest_node, weight=weight_fastest)
        safest_nodes = nx.shortest_path(G, orig_node, dest_node, weight=weight_safest)
    except nx.NetworkXNoPath as exc:
        raise RouteNotFoundError(
            "No walking path found between the selected origin and destination."
        ) from exc

    fastest = _summarize_path(G, fastest_nodes, alpha=None)
    safest = _summarize_path(G, safest_nodes, alpha=alpha)

    detour_ratio = (
        round(safest["distance_m"] / fastest["distance_m"], 2)
        if fastest["distance_m"] > 0
        else 1.0
    )
    detour_warning = None
    if detour_ratio > MAX_DETOUR_RATIO:
        detour_warning = (
            f"Safest route is {detour_ratio:.2f}x the fastest time "
            f"(exceeds {MAX_DETOUR_RATIO:.1f}x threshold). Consider lowering safety priority."
        )

    explanation, comparison = explain_routes(fastest, safest, time_str)

    return {
        "time": time_str,
        "alpha": alpha,
        "origin_snap_m": round(orig_snap_m, 1),
        "destination_snap_m": round(dest_snap_m, 1),
        "fastest": fastest,
        "safest": safest,
        "detour_ratio": detour_ratio,
        "detour_warning": detour_warning,
        "explanation": explanation,
        "comparison": comparison,
    }
