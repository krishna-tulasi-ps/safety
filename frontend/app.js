const API_BASE = "";

let map;
let areaBbox = null;
let originPoint = null;
let destPoint = null;
let originMarker = null;
let destMarker = null;
let fastestLayer = null;
let safestLayer = null;
let weakLayer = null;
let heatmapLayer = null;
let clickNext = "origin";

const el = (id) => document.getElementById(id);

function showBanner(msg, isError = false) {
  const banner = el("status-banner");
  banner.textContent = msg;
  banner.classList.remove("hidden", "error");
  if (isError) banner.classList.add("error");
}

function hideBanner() {
  el("status-banner").classList.add("hidden");
}

function safetyToColor(safety) {
  if (safety >= 0.7) return "#22c55e";
  if (safety >= 0.45) return "#f59e0b";
  return "#ef4444";
}

function setPoint(kind, lat, lon, label = null) {
  const latlng = [lat, lon];
  const text = `${lat.toFixed(5)}, ${lon.toFixed(5)}`;

  if (kind === "origin") {
    originPoint = { lat, lon };
    el("origin-coords").textContent = text;
    if (label) el("origin-input").value = label;
    if (originMarker) {
      originMarker.setLatLng(latlng);
    } else {
      originMarker = L.marker(latlng, { draggable: true })
        .addTo(map)
        .bindPopup("Origin (A)");
      originMarker.on("dragend", (e) => {
        const pos = e.target.getLatLng();
        setPoint("origin", pos.lat, pos.lng);
      });
    }
    clickNext = "dest";
  } else {
    destPoint = { lat, lon };
    el("dest-coords").textContent = text;
    if (label) el("dest-input").value = label;
    if (destMarker) {
      destMarker.setLatLng(latlng);
    } else {
      destMarker = L.marker(latlng, { draggable: true })
        .addTo(map)
        .bindPopup("Destination (B)");
      destMarker.on("dragend", (e) => {
        const pos = e.target.getLatLng();
        setPoint("dest", pos.lat, pos.lng);
      });
    }
    clickNext = "origin";
  }
}

async function initArea() {
  try {
    const res = await fetch(`${API_BASE}/api/areas`);
    const data = await res.json();
    areaBbox = data.bbox;
    el("area-label").textContent = `${data.place} (${data.source})`;

    map = L.map("map").setView([data.center.lat, data.center.lon], 15);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap contributors",
    }).addTo(map);

    map.on("click", (e) => {
      setPoint(clickNext, e.latlng.lat, e.latlng.lng);
    });

    // Load default sample points inside the area so user can test in 1 click
    loadSamplePoints();
  } catch (err) {
    showBanner(`Failed to connect to SafePath API: ${err.message}`, true);
  }
}

function loadSamplePoints() {
  if (!areaBbox) return;
  const latSpan = areaBbox.max_lat - areaBbox.min_lat;
  const lonSpan = areaBbox.max_lon - areaBbox.min_lon;
  setPoint(
    "origin",
    areaBbox.min_lat + latSpan * 0.25,
    areaBbox.min_lon + lonSpan * 0.25,
    "Sample Origin (South-West)"
  );
  setPoint(
    "dest",
    areaBbox.min_lat + latSpan * 0.80,
    areaBbox.min_lon + lonSpan * 0.80,
    "Sample Destination (North-East)"
  );
}

async function geocodePlace(kind) {
  const input = el(kind === "origin" ? "origin-input" : "dest-input");
  const query = input.value.trim();
  if (!query) return;

  showBanner(`Searching "${query}"...`);
  try {
    let url = `https://nominatim.openstreetmap.org/search?format=json&limit=1&q=${encodeURIComponent(query)}`;
    if (areaBbox) {
      url += `&viewbox=${areaBbox.min_lon},${areaBbox.max_lat},${areaBbox.max_lon},${areaBbox.min_lat}&bounded=1`;
    }
    const res = await fetch(url);
    const items = await res.json();
    if (!items.length) {
      showBanner(`No location found for "${query}" inside this neighborhood.`, true);
      return;
    }
    const item = items[0];
    setPoint(kind, parseFloat(item.lat), parseFloat(item.lon), item.display_name.split(",")[0]);
    map.panTo([parseFloat(item.lat), parseFloat(item.lon)]);
    hideBanner();
  } catch (err) {
    showBanner(`Search failed: ${err.message}`, true);
  }
}

function clearRouteLayers() {
  [fastestLayer, safestLayer, weakLayer].forEach((layer) => {
    if (layer) map.removeLayer(layer);
  });
}

async function findRoutes() {
  if (!originPoint || !destPoint) {
    showBanner("Please set both Origin and Destination on the map.", true);
    return;
  }

  const timeVal = el("time-input").value || "22:30";
  const alphaVal = parseFloat(el("alpha-slider").value);

  showBanner("Computing Fastest and Safest routes...");
  try {
    const res = await fetch(`${API_BASE}/api/route`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        origin: originPoint,
        destination: destPoint,
        time: timeVal,
        alpha: alphaVal,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      showBanner(data.detail || "Routing failed.", true);
      return;
    }

    hideBanner();
    clearRouteLayers();

    fastestLayer = L.polyline(data.fastest.coords_latlon, {
      color: "#3b82f6",
      weight: 5,
      opacity: 0.85,
      dashArray: "8, 6",
    }).addTo(map);

    safestLayer = L.polyline(data.safest.coords_latlon, {
      color: "#10b981",
      weight: 6,
      opacity: 0.95,
    }).addTo(map);

    weakLayer = L.layerGroup().addTo(map);
    [
      { label: "Fastest weakest segment", seg: data.fastest.weakest_segment },
      { label: "Safest weakest segment", seg: data.safest.weakest_segment },
    ].forEach(({ label, seg }) => {
      if (!seg || !seg.midpoint) return;
      L.circleMarker(seg.midpoint, {
        radius: 7,
        color: "#f59e0b",
        fillColor: "#fbbf24",
        fillOpacity: 0.9,
      })
        .bindPopup(
          `<strong>${label}</strong><br>${seg.name}<br>Safety: ${(seg.safety * 100).toFixed(0)}/100`
        )
        .addTo(weakLayer);
    });

    const bounds = L.latLngBounds([
      ...data.fastest.coords_latlon,
      ...data.safest.coords_latlon,
    ]);
    map.fitBounds(bounds, { padding: [40, 40] });

    el("results-section").classList.remove("hidden");
    el("explanation-box").textContent = data.explanation;

    const warnEl = el("detour-warning");
    if (data.detour_warning) {
      warnEl.textContent = data.detour_warning;
      warnEl.classList.remove("hidden");
    } else {
      warnEl.classList.add("hidden");
    }

    el("fastest-score").textContent = `${data.fastest.safety_score}/100`;
    el("fastest-time").textContent = data.fastest.time_min;
    el("fastest-dist").textContent = Math.round(data.fastest.distance_m);
    el("fastest-lamps").textContent = data.fastest.metrics.avg_lamp_density;
    el("fastest-weak").textContent = data.fastest.weakest_segment
      ? `Weakest: ${data.fastest.weakest_segment.name} (${Math.round(data.fastest.weakest_segment.safety * 100)}/100)`
      : "";

    el("safest-score").textContent = `${data.safest.safety_score}/100`;
    el("safest-time").textContent = data.safest.time_min;
    el("safest-dist").textContent = Math.round(data.safest.distance_m);
    el("safest-lamps").textContent = data.safest.metrics.avg_lamp_density;
    el("safest-weak").textContent = data.safest.weakest_segment
      ? `Weakest: ${data.safest.weakest_segment.name} (${Math.round(data.safest.weakest_segment.safety * 100)}/100)`
      : "";
  } catch (err) {
    showBanner(`Request error: ${err.message}`, true);
  }
}

async function toggleHeatmap(enabled) {
  if (heatmapLayer) {
    map.removeLayer(heatmapLayer);
    heatmapLayer = null;
  }
  if (!enabled) return;

  const timeVal = el("time-input").value || "22:30";
  showBanner("Loading street safety heatmap...");
  try {
    const res = await fetch(`${API_BASE}/api/heatmap?time=${encodeURIComponent(timeVal)}`);
    const data = await res.json();
    heatmapLayer = L.layerGroup();
    data.edges.forEach((edge) => {
      L.polyline(edge.coords, {
        color: safetyToColor(edge.safety),
        weight: 3,
        opacity: 0.65,
      })
        .bindTooltip(`${edge.name}: ${Math.round(edge.safety * 100)}/100`)
        .addTo(heatmapLayer);
    });
    heatmapLayer.addTo(map);
    hideBanner();
  } catch (err) {
    showBanner(`Heatmap failed: ${err.message}`, true);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  initArea();

  el("origin-search-btn").addEventListener("click", () => geocodePlace("origin"));
  el("dest-search-btn").addEventListener("click", () => geocodePlace("dest"));
  el("route-btn").addEventListener("click", findRoutes);
  el("demo-btn").addEventListener("click", () => {
    loadSamplePoints();
    findRoutes();
  });

  el("alpha-slider").addEventListener("input", (e) => {
    el("alpha-value").textContent = parseFloat(e.target.value).toFixed(1);
  });

  el("now-btn").addEventListener("click", () => {
    const now = new Date();
    const hh = String(now.getHours()).padStart(2, "0");
    const mm = String(now.getMinutes()).padStart(2, "0");
    el("time-input").value = `${hh}:${mm}`;
    if (el("heatmap-toggle").checked) toggleHeatmap(true);
  });

  document.querySelectorAll(".chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".chip").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      el("time-input").value = btn.dataset.time;
      if (el("heatmap-toggle").checked) toggleHeatmap(true);
    });
  });

  el("heatmap-toggle").addEventListener("change", (e) => {
    toggleHeatmap(e.target.checked);
  });
});
