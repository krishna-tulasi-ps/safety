"""Tests for FastAPI endpoints."""

from fastapi.testclient import TestClient

from app.graph_builder import build_fallback_graph
from app.main import app, set_graph


def test_api_endpoints():
    set_graph(build_fallback_graph())
    client = TestClient(app)

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    r_areas = client.get("/api/areas")
    assert r_areas.status_code == 200
    assert "bbox" in r_areas.json()

    r_route = client.post(
        "/api/route",
        json={
            "origin": {"lat": 12.9715, "lon": 77.6365},
            "destination": {"lat": 12.9796, "lon": 77.6455},
            "time": "22:30",
            "alpha": 3.0,
        },
    )
    assert r_route.status_code == 200
    body = r_route.json()
    assert "fastest" in body and "safest" in body and "explanation" in body

    r_heat = client.get("/api/heatmap?time=22:30")
    assert r_heat.status_code == 200
    assert r_heat.json()["count"] > 0

    r_bad = client.post(
        "/api/route",
        json={
            "origin": {"lat": 0.0, "lon": 0.0},
            "destination": {"lat": 12.9796, "lon": 77.6455},
            "time": "22:30",
        },
    )
    assert r_bad.status_code == 400
