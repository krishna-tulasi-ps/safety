"""Tests for Fastest vs Safest routing and explainability."""

import pytest

from app.explain import explain_routes
from app.graph_builder import build_fallback_graph
from app.routing import OutOfBoundsError, compute_routes


def test_routing_returns_valid_fastest_and_safest():
    G = build_fallback_graph()
    res = compute_routes(
        G,
        origin=(12.9715, 77.6365),
        destination=(12.9796, 77.6455),
        time_str="22:30",
        alpha=3.0,
    )
    fast = res["fastest"]
    safe = res["safest"]

    assert fast["distance_m"] > 0
    assert safe["distance_m"] >= fast["distance_m"]
    assert safe["safety_score"] >= fast["safety_score"]
    assert len(fast["coords_latlon"]) >= 2
    assert len(safe["coords_latlon"]) >= 2
    assert fast["weakest_segment"] is not None


def test_out_of_bounds_raises_clear_error():
    G = build_fallback_graph()
    with pytest.raises(OutOfBoundsError):
        compute_routes(
            G,
            origin=(28.6139, 77.2090),  # New Delhi, far outside Indiranagar
            destination=(12.9796, 77.6455),
            time_str="22:30",
        )


def test_explain_output_is_deterministic():
    G = build_fallback_graph()
    res1 = compute_routes(G, (12.9715, 77.6365), (12.9796, 77.6455), "22:30", alpha=3.0)
    res2 = compute_routes(G, (12.9715, 77.6365), (12.9796, 77.6455), "22:30", alpha=3.0)
    assert res1["explanation"] == res2["explanation"]

    text, comp = explain_routes(res1["fastest"], res1["safest"], "22:30")
    assert "Safest route:" in text
    assert "verdict" in comp
