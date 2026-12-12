"""Download OSM walking network, attach environmental safety features, and cache to disk."""

from __future__ import annotations

import logging
import math
import pickle
from pathlib import Path
from typing import Any

import geopandas as gpd
import networkx as nx
import numpy as np
from shapely.geometry import LineString, Point

from app.config import BUFFER_METERS, DEFAULT_PLACE, place_to_cache_path

logger = logging.getLogger(__name__)

ROAD_BASE_SCORES: dict[str, float] = {
    "primary": 0.85,
    "primary_link": 0.80,
    "secondary": 0.85,
    "secondary_link": 0.80,
    "tertiary": 0.75,
    "tertiary_link": 0.70,
    "residential": 0.65,
    "living_street": 0.70,
    "pedestrian": 0.65,
    "unclassified": 0.55,
    "footway": 0.45,
    "cycleway": 0.45,
    "service": 0.35,
    "path": 0.25,
    "track": 0.25,
    "steps": 0.25,
}

SIDEWALK_POSITIVE = {"both", "left", "right", "yes", "separate"}


def _first_str(value: Any) -> str | None:
    """Safely extract a lowercase string from an OSM tag that may be list, str, or NaN."""
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, (list, tuple)):
        if not value:
            return None
        value = value[0]
    s = str(value).strip()
    return s if s and s.lower() != "nan" else None


def _parse_lit_tag(data: dict[str, Any]) -> int:
    """Return 1 if lit=yes, 0 if lit=no, -1 if unknown."""
    raw = _first_str(data.get("lit"))
    if raw is None:
        return -1
    low = raw.lower()
    if low in {"yes", "true", "1", "24/7", "automatic", "sunset-sunrise"}:
        return 1
    if low in {"no", "false", "0", "disused"}:
        return 0
    return -1


def _compute_road_class_score(data: dict[str, Any], lit_tag: int) -> float:
    """Compute a 0-1 road class & sidewalk score from OSM highway/sidewalk tags."""
    hw = (_first_str(data.get("highway")) or "unclassified").lower()
    base = ROAD_BASE_SCORES.get(hw, 0.50)

    sidewalk = (_first_str(data.get("sidewalk")) or "").lower()
    if sidewalk in SIDEWALK_POSITIVE:
        base = min(1.0, base + 0.15)

    if hw in {"footway", "path", "service", "steps"} and lit_tag == 0:
        base = max(0.05, base - 0.15)

    return round(float(base), 4)


def _fetch_features(ox: Any, place: str, tags: dict[str, Any], crs: Any) -> gpd.GeoDataFrame:
    """Fetch OSM features for a place and project to metric CRS; return empty GDF on failure."""
    try:
        gdf = ox.features_from_place(place, tags=tags)
        if gdf is None or gdf.empty:
            return gpd.GeoDataFrame(geometry=[], crs=crs)
        gdf = gdf.to_crs(crs)
        # Convert polygons to centroids for fast point-like distance/buffer checks
        gdf = gdf.copy()
        gdf["geometry"] = gdf.geometry.centroid
        return gdf
    except Exception as exc:
        logger.warning("Feature query %s failed (%s); continuing with empty layer.", tags, exc)
        return gpd.GeoDataFrame(geometry=[], crs=crs)


def _nearest_distance_m(geom: Any, target_gdf: gpd.GeoDataFrame) -> float:
    """Return distance in meters from geom to nearest geometry in target_gdf."""
    if target_gdf.empty:
        return float("inf")
    try:
        idx = target_gdf.sindex.nearest(geom, return_all=False)[1][0]
        nearest_geom = target_gdf.geometry.iloc[idx]
        return float(geom.distance(nearest_geom))
    except Exception:
        dists = target_gdf.geometry.distance(geom)
        return float(dists.min()) if len(dists) else float("inf")


def _extract_bbox(G: nx.MultiDiGraph) -> dict[str, float]:
    """Compute lat/lon bounding box from graph nodes."""
    lats = [float(d["y"]) for _, d in G.nodes(data=True)]
    lons = [float(d["x"]) for _, d in G.nodes(data=True)]
    return {
        "min_lat": min(lats),
        "max_lat": max(lats),
        "min_lon": min(lons),
        "max_lon": max(lons),
    }


def build_osm_graph(place: str = DEFAULT_PLACE) -> nx.MultiDiGraph:
    """Download walking network and environmental features from OSM for `place`."""
    import osmnx as ox

    logger.info("Downloading OSM walking network for %s...", place)
    G = ox.graph_from_place(place, network_type="walk", simplify=True)
    G_proj = ox.project_graph(G)
    metric_crs = G_proj.graph["crs"]

    lamps_gdf = _fetch_features(ox, place, {"highway": "street_lamp"}, metric_crs)
    pois_gdf = _fetch_features(
        ox,
        place,
        {
            "amenity": [
                "restaurant",
                "cafe",
                "pharmacy",
                "hospital",
                "atm",
                "bank",
                "fuel",
            ],
            "shop": True,
        },
        metric_crs,
    )
    services_gdf = _fetch_features(
        ox,
        place,
        {"amenity": ["police", "hospital", "fire_station"]},
        metric_crs,
    )
    transit_gdf = _fetch_features(
        ox,
        place,
        {"highway": "bus_stop", "public_transport": True},
        metric_crs,
    )

    lamps_sindex = lamps_gdf.sindex if not lamps_gdf.empty else None
    pois_sindex = pois_gdf.sindex if not pois_gdf.empty else None

    for u, v, k, data in G.edges(keys=True, data=True):
        proj_data = G_proj.edges[u, v, k]
        edge_geom_proj = proj_data.get("geometry")
        if edge_geom_proj is None:
            p1 = (G_proj.nodes[u]["x"], G_proj.nodes[u]["y"])
            p2 = (G_proj.nodes[v]["x"], G_proj.nodes[v]["y"])
            edge_geom_proj = LineString([p1, p2])

        length_m = float(data.get("length", proj_data.get("length", edge_geom_proj.length)))
        length_m = max(length_m, 1.0)
        buf = edge_geom_proj.buffer(BUFFER_METERS)

        # 1. Streetlight density per 100m
        lamp_count = 0
        if lamps_sindex is not None:
            cand_idx = list(lamps_sindex.intersection(buf.bounds))
            if cand_idx:
                lamp_count = int(lamps_gdf.geometry.iloc[cand_idx].intersects(buf).sum())
        lamp_density = (lamp_count / length_m) * 100.0

        # 2. Lit tag
        lit_tag = _parse_lit_tag(data)

        # 3. POIs within buffer (store opening_hours for dynamic time-of-day evaluation)
        poi_hours: list[str | None] = []
        if pois_sindex is not None:
            cand_idx = list(pois_sindex.intersection(buf.bounds))
            if cand_idx:
                sub = pois_gdf.iloc[cand_idx]
                matched = sub[sub.geometry.intersects(buf)]
                if "opening_hours" in matched.columns:
                    for val in matched["opening_hours"]:
                        poi_hours.append(_first_str(val))
                else:
                    poi_hours.extend([None] * len(matched))

        # 4. Road class & sidewalk
        road_class_score = _compute_road_class_score(data, lit_tag)

        # 5. Service & transit proximity
        centroid = edge_geom_proj.centroid
        service_dist = _nearest_distance_m(centroid, services_gdf)
        service_prox = math.exp(-service_dist / 800.0) if math.isfinite(service_dist) else 0.25

        transit_dist = _nearest_distance_m(centroid, transit_gdf)
        transit_prox = math.exp(-transit_dist / 400.0) if math.isfinite(transit_dist) else 0.25

        # 6. Data confidence (fraction of environmental signals available)
        signals_present = sum(
            [
                lit_tag != -1 or lamp_count > 0,
                len(poi_hours) > 0,
                _first_str(data.get("highway")) is not None,
                math.isfinite(service_dist),
                math.isfinite(transit_dist),
            ]
        )
        data_confidence = round(0.2 + 0.8 * (signals_present / 5.0), 2)

        # 7. Lat/lon polyline coordinates for fast rendering
        geom_wgs = data.get("geometry")
        if geom_wgs is not None:
            coords_latlon = [[float(lat), float(lon)] for lon, lat in geom_wgs.coords]
        else:
            coords_latlon = [
                [float(G.nodes[u]["y"]), float(G.nodes[u]["x"])],
                [float(G.nodes[v]["y"]), float(G.nodes[v]["x"])],
            ]

        street_name = _first_str(data.get("name")) or _first_str(data.get("highway")) or "Unnamed street"

        data["length"] = length_m
        data["lamp_density"] = round(lamp_density, 3)
        data["lit_tag"] = lit_tag
        data["poi_hours"] = poi_hours
        data["road_class_score"] = road_class_score
        data["service_distance_m"] = round(service_dist, 1) if math.isfinite(service_dist) else 1500.0
        data["service_proximity"] = round(service_prox, 4)
        data["transit_distance_m"] = round(transit_dist, 1) if math.isfinite(transit_dist) else 800.0
        data["transit_proximity"] = round(transit_prox, 4)
        data["data_confidence"] = data_confidence
        data["coords_latlon"] = coords_latlon
        data["street_name"] = street_name

    G.graph["place"] = place
    G.graph["source"] = "osm"
    G.graph["bbox"] = _extract_bbox(G)
    return G


def build_fallback_graph(place: str = DEFAULT_PLACE) -> nx.MultiDiGraph:
    """Create a realistic bundled Indiranagar sample graph when OSM is unavailable."""
    G = nx.MultiDiGraph()
    G.graph["crs"] = "EPSG:4326"

    # 4x4 grid around Indiranagar, Bengaluru (100ft Rd, 12th Main, CMH Rd, inner lanes)
    lats = [12.9715, 12.9742, 12.9769, 12.9796]
    lons = [77.6365, 77.6395, 77.6425, 77.6455]

    node_id = 1
    grid: dict[tuple[int, int], int] = {}
    for r, lat in enumerate(lats):
        for c, lon in enumerate(lons):
            G.add_node(node_id, y=lat, x=lon)
            grid[(r, c)] = node_id
            node_id += 1

    def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        r_earth = 6371000.0
        p1, p2 = math.radians(lat1), math.radians(lat2)
        dp = math.radians(lat2 - lat1)
        dl = math.radians(lon2 - lon1)
        a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        return 2 * r_earth * math.asin(math.sqrt(a))

    def add_bi_edge(
        u: int,
        v: int,
        name: str,
        highway: str,
        lamp_density: float,
        lit_tag: int,
        poi_hours: list[str | None],
        service_dist: float,
        transit_dist: float,
    ) -> None:
        u_lat, u_lon = G.nodes[u]["y"], G.nodes[u]["x"]
        v_lat, v_lon = G.nodes[v]["y"], G.nodes[v]["x"]
        length = round(haversine_m(u_lat, u_lon, v_lat, v_lon), 1)
        road_score = _compute_road_class_score({"highway": highway, "sidewalk": "both" if highway in {"primary", "secondary"} else "no"}, lit_tag)
        attrs = {
            "length": length,
            "highway": highway,
            "street_name": name,
            "lamp_density": lamp_density,
            "lit_tag": lit_tag,
            "poi_hours": poi_hours,
            "road_class_score": road_score,
            "service_distance_m": service_dist,
            "service_proximity": round(math.exp(-service_dist / 800.0), 4),
            "transit_distance_m": transit_dist,
            "transit_proximity": round(math.exp(-transit_dist / 400.0), 4),
            "data_confidence": 0.9,
        }
        G.add_edge(u, v, **attrs, coords_latlon=[[u_lat, u_lon], [v_lat, v_lon]])
        G.add_edge(v, u, **attrs, coords_latlon=[[v_lat, v_lon], [u_lat, u_lon]])

    # Horizontal streets
    for r in range(4):
        for c in range(3):
            u, v = grid[(r, c)], grid[(r, c + 1)]
            if r == 3:
                # CMH Road (busy, well-lit, open shops late)
                add_bi_edge(u, v, "CMH Road", "primary", 4.2, 1, ["08:00-23:30", "24/7", "10:00-23:00"], 180.0, 90.0)
            elif r == 1:
                # 12th Main Road (cafes & shops)
                add_bi_edge(u, v, "12th Main Road", "secondary", 3.5, 1, ["09:00-23:30", "11:00-23:00"], 320.0, 220.0)
            else:
                # Quiet inner residential lanes
                add_bi_edge(u, v, f"{r + 4}th Cross Lane", "residential", 0.6, 0, [], 650.0, 480.0)

    # Vertical streets
    for c in range(4):
        for r in range(3):
            u, v = grid[(r, c)], grid[(r + 1, c)]
            if c == 2:
                # 100 Feet Road (major arterial, very well lit, late-night amenities)
                add_bi_edge(u, v, "100 Feet Road", "primary", 4.8, 1, ["24/7", "09:00-23:59", "08:00-23:00", "11:00-23:30"], 150.0, 80.0)
            elif c == 0:
                # 80 Feet Road
                add_bi_edge(u, v, "80 Feet Road", "secondary", 3.0, 1, ["09:00-22:30", None], 280.0, 190.0)
            else:
                # Darker shortcut alley / footway
                add_bi_edge(u, v, f"Inner Footpath {c}", "footway", 0.3, 0, [], 720.0, 520.0)

    G.graph["place"] = place
    G.graph["source"] = "fallback"
    G.graph["bbox"] = _extract_bbox(G)
    return G


def save_graph(G: nx.MultiDiGraph, cache_path: Path) -> None:
    """Persist graph to disk as a pickle file."""
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with open(cache_path, "wb") as f:
        pickle.dump(G, f, protocol=pickle.HIGHEST_PROTOCOL)


def load_graph(cache_path: Path) -> nx.MultiDiGraph:
    """Load cached graph from disk."""
    with open(cache_path, "rb") as f:
        return pickle.load(f)


def load_or_build_graph(
    place: str = DEFAULT_PLACE,
    force_rebuild: bool = False,
    allow_fallback: bool = True,
) -> nx.MultiDiGraph:
    """Load cached graph for `place`, or build from OSM (with optional fallback)."""
    cache_path = place_to_cache_path(place)
    if cache_path.exists() and not force_rebuild:
        logger.info("Loading cached graph from %s", cache_path)
        return load_graph(cache_path)

    try:
        G = build_osm_graph(place)
        save_graph(G, cache_path)
        return G
    except Exception as exc:
        if not allow_fallback:
            raise
        logger.warning("OSM build failed (%s). Using bundled fallback graph.", exc)
        G = build_fallback_graph(place)
        save_graph(G, cache_path)
        return G
