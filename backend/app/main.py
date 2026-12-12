"""FastAPI application for SafePath: REST API + static Leaflet frontend."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import DEFAULT_ALPHA, DEFAULT_PLACE, FRONTEND_DIR, parse_time_str
from app.graph_builder import load_or_build_graph
from app.routing import OutOfBoundsError, RouteNotFoundError, compute_routes
from app.safety import score_graph

logger = logging.getLogger(__name__)

_GRAPH: Any = None


def get_graph() -> Any:
    """Return the loaded street graph, loading/building it if not yet initialized."""
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = load_or_build_graph(DEFAULT_PLACE)
    return _GRAPH


def set_graph(graph: Any) -> None:
    """Override the active graph (useful for testing)."""
    global _GRAPH
    _GRAPH = graph


@asynccontextmanager
async def lifespan(_app: FastAPI):
    get_graph()
    yield


app = FastAPI(
    title="SafePath API",
    description="Safety-aware pedestrian route planner using OpenStreetMap environmental signals.",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class LatLon(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)


class RouteRequest(BaseModel):
    origin: LatLon
    destination: LatLon
    time: str = Field(default="22:00", description="Query time in HH:MM format")
    alpha: float = Field(default=DEFAULT_ALPHA, ge=0.0, le=5.0)


@app.get("/api/health")
def health() -> dict[str, Any]:
    """Health check and loaded graph summary."""
    G = get_graph()
    return {
        "status": "ok",
        "place": G.graph.get("place", DEFAULT_PLACE),
        "source": G.graph.get("source", "unknown"),
        "nodes": G.number_of_nodes(),
        "edges": G.number_of_edges(),
    }


@app.get("/api/areas")
def areas() -> dict[str, Any]:
    """Return the active neighborhood name, center, and bounding box."""
    G = get_graph()
    bbox = G.graph.get("bbox", {})
    center_lat = (bbox["min_lat"] + bbox["max_lat"]) / 2.0
    center_lon = (bbox["min_lon"] + bbox["max_lon"]) / 2.0
    return {
        "place": G.graph.get("place", DEFAULT_PLACE),
        "source": G.graph.get("source", "unknown"),
        "center": {"lat": round(center_lat, 6), "lon": round(center_lon, 6)},
        "bbox": bbox,
    }


@app.post("/api/route")
def route(req: RouteRequest) -> dict[str, Any]:
    """Compute Fastest and Safest routes with explanation."""
    try:
        parse_time_str(req.time)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    G = get_graph()
    try:
        return compute_routes(
            G,
            origin=(req.origin.lat, req.origin.lon),
            destination=(req.destination.lat, req.destination.lon),
            time_str=req.time,
            alpha=req.alpha,
        )
    except OutOfBoundsError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RouteNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/heatmap")
def heatmap(time: str = Query(default="22:00", description="Time in HH:MM")) -> dict[str, Any]:
    """Return all street edges with their safety scores for the requested time."""
    try:
        parse_time_str(time)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    G = get_graph()
    score_graph(G, time)

    edges: list[dict[str, Any]] = []
    for _, _, _, data in G.edges(keys=True, data=True):
        edges.append(
            {
                "coords": data.get("coords_latlon", []),
                "safety": round(float(data.get("safety", 0.5)), 3),
                "name": data.get("street_name", "Street"),
            }
        )
    return {"time": time, "count": len(edges), "edges": edges}


if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
