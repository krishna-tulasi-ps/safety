"""Tests for environmental safety scoring."""

from app.graph_builder import build_fallback_graph
from app.safety import compute_edge_safety, score_graph


def test_more_lamps_increases_safety_at_night():
    base_edge = {
        "lamp_density": 0.2,
        "lit_tag": -1,
        "poi_hours": [],
        "road_class_score": 0.5,
        "service_proximity": 0.4,
        "transit_proximity": 0.4,
    }
    bright_edge = {**base_edge, "lamp_density": 4.0, "lit_tag": 1}

    low_score = compute_edge_safety(base_edge, "22:30")["safety"]
    high_score = compute_edge_safety(bright_edge, "22:30")["safety"]
    assert high_score > low_score


def test_time_of_day_weights_change_scores():
    # Unlit residential street with closed-at-night shop, good road_class & transit
    edge = {
        "lamp_density": 0.0,
        "lit_tag": 0,
        "poi_hours": ["09:00-18:00"],
        "road_class_score": 0.85,
        "service_proximity": 0.5,
        "transit_proximity": 0.9,
    }
    day_score = compute_edge_safety(edge, "12:00")["safety"]
    night_score = compute_edge_safety(edge, "23:00")["safety"]
    assert day_score > night_score


def test_missing_opening_hours_counts_half_weight():
    edge_unknown = {
        "lamp_density": 1.0,
        "lit_tag": -1,
        "poi_hours": [None, None],
        "road_class_score": 0.5,
        "service_proximity": 0.5,
        "transit_proximity": 0.5,
    }
    res = compute_edge_safety(edge_unknown, "22:00")
    assert res["open_poi_count"] == 1.0


def test_score_graph_attaches_safety():
    G = build_fallback_graph()
    score_graph(G, "22:30")
    for _, _, _, data in G.edges(keys=True, data=True):
        assert 0.0 <= data["safety"] <= 1.0
