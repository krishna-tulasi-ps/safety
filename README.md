# SafePath — Safety-Aware Pedestrian Route Planner

SafePath scores streets using **physical environmental signals from OpenStreetMap** (no crowdsourced user reports required) and returns both a **Fastest** route and a **Safest** route with a plain-English explanation.

## Features
- **Environmental safety scoring (0–100)** from:
  - Streetlight density (`highway=street_lamp`, `lit=yes/no`)
  - Open shops, cafés, pharmacies, ATMs, and fuel stations at the query time (`opening_hours`)
  - Road class & sidewalk presence
  - Proximity to police stations, hospitals, and fire stations
  - Proximity to bus/transit stops
- **Time-of-day weighting**: Daytime (06:00–18:00), Evening (18:00–21:00), Night (21:00–06:00)
- **Dual mode**: Runs in both the **terminal (CLI)** and **browser (Leaflet Web UI)** using the same core Python modules
- **Offline-ready**: Caches the neighborhood graph to `data/cache/` and includes a bundled fallback graph if OSM is unreachable

---

## Setup

```bash
cd safepath
python -m venv .venv

# Windows (PowerShell)
.\.venv\Scripts\Activate.ps1

# macOS / Linux
source .venv/bin/activate

pip install -r backend/requirements.txt
```

## Quick Launcher (`run.py`)

From the `safepath/` root folder:

```bash
# Web mode (starts FastAPI + opens browser automatically)
.venv\Scripts\python.exe run.py
.venv\Scripts\python.exe run.py --port 8010

# CLI mode
.venv\Scripts\python.exe run.py cli route --from "12.9784,77.6408" --to "12.9719,77.6412" --time 22:30 --alpha 3
```

## 1. Build & Cache the Neighborhood Graph

Default area is **Indiranagar, Bengaluru, India**:

```bash
cd backend
python cli.py build --place "Indiranagar, Bengaluru, India"
```

## 2. Run in Terminal (CLI)

```bash
cd backend
python cli.py route --from "12.9784,77.6408" --to "12.9719,77.6412" --time 22:30 --alpha 3
```

Export both routes to GeoJSON:

```bash
python cli.py route --from "12.9784,77.6408" --to "12.9719,77.6412" --time 22:30 --alpha 3 --out route.geojson
```

## 3. Run in Browser (Web UI)

```bash
cd backend
python cli.py serve --port 8000
```

Then open **http://localhost:8000** in your browser.

---

## Run Tests

```bash
cd backend
pytest
```

---

## Limitations & Ethics
- **OSM coverage varies**: Streetlight (`highway=street_lamp`, `lit=*`) and `opening_hours` tags in OpenStreetMap may be incomplete in some neighborhoods. SafePath tracks a `data_confidence` score and treats missing `opening_hours` at 50% weight.
- **Heuristic, not a guarantee**: A higher SafePath score reflects environmental proxies for visibility and footfall, not a guarantee of personal safety. Always exercise personal judgment.
- **No user surveillance**: SafePath does not collect or require user location tracking or crowdsourced incident reports.
