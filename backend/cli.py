"""SafePath CLI: build cached graph, compute routes in terminal, or serve the web UI."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import typer
import uvicorn

# Ensure `app` package is importable regardless of working directory
BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import DEFAULT_ALPHA, DEFAULT_PLACE, parse_time_str
from app.graph_builder import load_or_build_graph
from app.routing import OutOfBoundsError, RouteNotFoundError, compute_routes

cli = typer.Typer(help="SafePath: Safety-aware pedestrian route planner.")


def _parse_latlon(value: str) -> tuple[float, float]:
    parts = [p.strip() for p in value.split(",")]
    if len(parts) != 2:
        raise typer.BadParameter(f"Expected 'lat,lon', got '{value}'.")
    try:
        return float(parts[0]), float(parts[1])
    except ValueError as exc:
        raise typer.BadParameter(f"Invalid coordinates '{value}'.") from exc


@cli.command()
def build(
    place: str = typer.Option(DEFAULT_PLACE, "--place", help="OSM place name to download."),
    force: bool = typer.Option(False, "--force", help="Rebuild even if cache exists."),
    no_fallback: bool = typer.Option(False, "--no-fallback", help="Fail if OSM download fails."),
) -> None:
    """Download and cache the OSM walking network with safety features."""
    typer.echo(f"Building SafePath graph for: {place} ...")
    G = load_or_build_graph(place=place, force_rebuild=force, allow_fallback=not no_fallback)
    typer.echo(
        f"Ready! Source={G.graph.get('source')} | "
        f"Nodes={G.number_of_nodes()} | Edges={G.number_of_edges()}"
    )


@cli.command()
def route(
    origin: str = typer.Option(..., "--from", help="Origin as 'lat,lon'."),
    destination: str = typer.Option(..., "--to", help="Destination as 'lat,lon'."),
    time: str = typer.Option("22:30", "--time", help="Time of day in HH:MM."),
    alpha: float = typer.Option(DEFAULT_ALPHA, "--alpha", min=0.0, max=5.0, help="Safety priority (0-5)."),
    place: str = typer.Option(DEFAULT_PLACE, "--place", help="Neighborhood name."),
    out: Path | None = typer.Option(None, "--out", help="Optional GeoJSON output path."),
) -> None:
    """Compute Fastest and Safest routes and print a comparison table."""
    try:
        parse_time_str(time)
    except ValueError as exc:
        typer.secho(f"Error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1)

    orig_latlon = _parse_latlon(origin)
    dest_latlon = _parse_latlon(destination)

    G = load_or_build_graph(place=place)
    try:
        result = compute_routes(G, orig_latlon, dest_latlon, time_str=time, alpha=alpha)
    except (OutOfBoundsError, RouteNotFoundError) as exc:
        typer.secho(f"Error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1)

    fast = result["fastest"]
    safe = result["safest"]

    typer.echo("")
    typer.secho(f"SafePath Route Comparison ({place} @ {time}, alpha={alpha})", bold=True)
    typer.echo("-" * 74)
    typer.echo(f"{'Metric':<24} | {'Fastest':<22} | {'Safest':<22}")
    typer.echo("-" * 74)
    typer.echo(f"{'Time (min)':<24} | {fast['time_min']:<22} | {safe['time_min']:<22}")
    typer.echo(f"{'Distance (m)':<24} | {fast['distance_m']:<22} | {safe['distance_m']:<22}")
    typer.echo(f"{'Safety Score (0-100)':<24} | {fast['safety_score']:<22} | {safe['safety_score']:<22}")
    typer.echo(f"{'Avg Lamps / 100m':<24} | {fast['metrics']['avg_lamp_density']:<22} | {safe['metrics']['avg_lamp_density']:<22}")
    typer.echo(f"{'Open Shops/POIs':<24} | {fast['metrics']['total_open_pois']:<22} | {safe['metrics']['total_open_pois']:<22}")
    typer.echo("-" * 74)
    typer.secho(result["explanation"], fg=typer.colors.GREEN, bold=True)

    if result.get("detour_warning"):
        typer.secho(f"Warning: {result['detour_warning']}", fg=typer.colors.YELLOW)

    if safe.get("weakest_segment"):
        ws = safe["weakest_segment"]
        typer.echo(
            f"Weakest safest-route segment: {ws['name']} "
            f"(safety={ws['safety'] * 100:.0f}/100, {ws['length_m']} m)"
        )

    if out is not None:
        geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {
                        "route": "fastest",
                        "time_min": fast["time_min"],
                        "distance_m": fast["distance_m"],
                        "safety_score": fast["safety_score"],
                    },
                    "geometry": fast["geometry"],
                },
                {
                    "type": "Feature",
                    "properties": {
                        "route": "safest",
                        "time_min": safe["time_min"],
                        "distance_m": safe["distance_m"],
                        "safety_score": safe["safety_score"],
                    },
                    "geometry": safe["geometry"],
                },
            ],
        }
        out.write_text(json.dumps(geojson, indent=2), encoding="utf-8")
        typer.echo(f"Saved GeoJSON to {out}")


@cli.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host", help="Bind host."),
    port: int = typer.Option(8000, "--port", help="Bind port."),
) -> None:
    """Start the SafePath web server (API + Leaflet UI)."""
    typer.echo(f"Starting SafePath at http://{host}:{port} ...")
    uvicorn.run("app.main:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    cli()
