const map = L.map("map", { preferCanvas: true }).setView([-34.6037, -58.3816], 14);

L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: "&copy; OpenStreetMap contributors"
}).addTo(map);

const groups = {
  cells: L.layerGroup().addTo(map),
  mappers: L.layerGroup().addTo(map),
  consumers: L.layerGroup().addTo(map),
  aps: L.layerGroup(),
  trails: L.layerGroup().addTo(map),
  truth: L.layerGroup()
};

function layerToggle(id, groupName) {
  document.getElementById(id).addEventListener("change", ev => {
    if (ev.target.checked) groups[groupName].addTo(map);
    else map.removeLayer(groups[groupName]);
  });
}

layerToggle("layerCells", "cells");
layerToggle("layerMappers", "mappers");
layerToggle("layerConsumers", "consumers");
layerToggle("layerAPs", "aps");
layerToggle("layerTrails", "trails");
layerToggle("debugTruth", "truth");

function fmt(v, suffix="") {
  if (v === null || v === undefined) return "—";
  return `${v}${suffix}`;
}

function metric(k, v) {
  return `<div class="metric"><div class="v">${v}</div><div class="k">${k}</div></div>`;
}

function cellStyle(c) {
  // Cobertura visual:
  // 0 = casi transparente; 1 = bien cubierta.
  const alpha = 0.10 + Math.min(0.55, c.coverage * 0.45);
  let fill = "#ef4444";
  if (c.fresh_mapping) fill = "#06b6d4";
  else if (c.coverage >= 1.0) fill = "#22c55e";
  else if (c.coverage >= 0.5) fill = "#eab308";

  return {
    color: "#64748b",
    weight: 0.6,
    fillColor: fill,
    fillOpacity: alpha
  };
}

function circle(lat, lon, color, radius, popup) {
  const m = L.circleMarker([lat, lon], {
    radius,
    color,
    weight: 1,
    fillColor: color,
    fillOpacity: 0.85
  });
  if (popup) m.bindPopup(popup);
  return m;
}

function render(state) {
  const m = state.metrics;

  document.getElementById("metrics").innerHTML =
    metric(
      "Calles",
      state.meta.road_source === "osm"
        ? `OSM (${state.meta.osm_nodes || "?"} nodos)`
        : "fallback"
    ) +
    metric("Paso", state.meta.step) +
    metric("Localizados", `${m.located_now}/${m.consumers}`) +
    metric("AP trusted", m.trusted) +
    metric("AP candidate", m.candidate) +
    metric("AP mobile", m.mobile) +
    metric("Weak→trusted", m.weak_promotions) +
    metric("P50 error", fmt(m.error_p50_m, " m")) +
    metric("P90 error", fmt(m.error_p90_m, " m")) +
    metric("Cache hit", `${Math.round(m.cache_hit_rate * 100)}%`) +
    metric("Tráfico", `${m.total_traffic_kib} KiB`) +
    metric("Celdas cubiertas", `${m.covered_cells}/${m.knowledge_cells}`) +
    metric("Mapa histórico", m.stored_map_now) +
    metric("Sin posición", m.lost_now) +
    metric("Pérdidas acumul.", m.loss_events) +
    metric("Recuperaciones", m.recoveries) +
    metric("Backend queries", m.queries);

  const diagnostics = [];
  if (state.meta.road_source !== "osm" && state.meta.road_error) {
    diagnostics.push(`OSM FALLBACK: ${state.meta.road_error}`);
  }

  document.getElementById("events").innerHTML =
    diagnostics.concat(m.events || [])
      .map(e => `<div class="event">${escapeHtml(e)}</div>`)
      .join("");

  groups.cells.clearLayers();
  for (const c of state.cells) {
    const poly = L.polygon(c.polygon, cellStyle(c));
    poly.bindPopup(
      `<b>Celda ${c.id}</b><br>` +
      `Trusted AP: ${c.trusted}<br>` +
      `Candidate AP: ${c.candidate}<br>` +
      `Mobile AP: ${c.mobile}<br>` +
      `Mappers: ${c.mappers}<br>` +
      `Consumers: ${c.consumers}<br>` +
      `Coverage: ${(c.coverage * 100).toFixed(0)}%<br>` +
      `Confidence: ${c.confidence}<br>` +
      `Último mapper: ${c.last_mapper_age_s === null ? "nunca" : c.last_mapper_age_s + "s simulados"}`
    );
    poly.addTo(groups.cells);
  }

  groups.mappers.clearLayers();
  groups.consumers.clearLayers();
  groups.trails.clearLayers();
  groups.truth.clearLayers();

  for (const d of state.devices) {
    if (d.kind === "mapper") {
      circle(
        d.lat, d.lon,
        d.online ? "#22c55e" : "#64748b",
        5,
        `<b>${d.id}</b><br>GPS mapper<br>scans=${d.scans}<br>online=${d.online}`
      ).addTo(groups.mappers);

      if (d.trail && d.trail.length > 1) {
        L.polyline(d.trail, {
          color: "#22c55e", weight: 2, opacity: 0.48
        }).addTo(groups.trails);
      }
    } else {
      let color = "#f97316";
      if (d.mode === "mapped_area") color = "#3b82f6";
      if (d.mode === "stored_map") color = "#22d3ee";
      if (d.mode === "cache") color = "#a78bfa";

      if (d.located && d.lat !== null) {
        circle(
          d.lat, d.lon,
          color,
          4.5,
          `<b>${d.id}</b><br>` +
          `posición: ESTIMADA<br>` +
          `modo=${d.mode}<br>` +
          `confidence=${d.confidence}<br>` +
          `accuracy≈${d.accuracy_m ?? "—"}m<br>` +
          `matched=${d.matched}<br>` +
          `nearest mapper≈${d.nearest_mapper_m ?? "—"}m<br>` +
          `queries=${d.backend_queries}<br>` +
          `cache=${d.cache_reuses}<br>` +
          `loss/recover=${d.lost_events}/${d.recovered_events}`
        ).addTo(groups.consumers);
      } else {
        // Un consumer perdido no tiene posición estimada.
        // Se muestra en su ground truth únicamente como indicador de simulación,
        // con borde/estilo distinto; no se usa por el backend.
        circle(
          d.real_lat, d.real_lon,
          "#f97316",
          4,
          `<b>${d.id}</b><br>SIN POSICIÓN DEL BACKEND<br>` +
          `matched=${d.matched}<br>` +
          `ground truth usado sólo por simulación`
        ).addTo(groups.consumers);
      }

      // Recorrido estimado: cortar la línea cada vez que hubo pérdida.
      if (d.trail && d.trail.length) {
        let segment = [];
        for (const pt of d.trail) {
          if (pt === null) {
            if (segment.length > 1) {
              L.polyline(segment, {color, weight:2, opacity:0.55}).addTo(groups.trails);
            }
            segment = [];
          } else {
            segment.push(pt);
          }
        }
        if (segment.length > 1) {
          L.polyline(segment, {color, weight:2, opacity:0.55}).addTo(groups.trails);
        }
      }

      // Ground truth sólo debug.
      circle(
        d.real_lat, d.real_lon,
        "#f43f5e",
        2,
        `<b>${d.id}</b><br>GROUND TRUTH — SOLO SIMULADOR`
      ).addTo(groups.truth);

      if (document.getElementById("debugTruth").checked) {
        if (d.real_trail && d.real_trail.length > 1) {
          L.polyline(
            d.real_trail,
            {color:"#f43f5e", weight:1, opacity:0.28}
          ).addTo(groups.truth);
        }
        if (d.located && d.lat !== null) {
          L.polyline(
            [[d.lat, d.lon], [d.real_lat, d.real_lon]],
            {color:"#f43f5e", weight:1, opacity:0.5}
          ).addTo(groups.truth);
        }
      }
    }
  }

  groups.aps.clearLayers();
  for (const ap of state.aps) {
    let color = "#a3e635";
    if (ap.status === "candidate") color = "#f59e0b";
    if (ap.status === "mobile") color = "#ef4444";

    circle(
      ap.lat, ap.lon,
      color,
      2.5,
      `<b>${ap.ssid || ap.bssid}</b><br>` +
      `${ap.bssid}<br>` +
      `status=${ap.status}<br>` +
      `confidence=${ap.confidence}<br>` +
      `strong=${ap.strong}<br>` +
      `weak=${ap.weak}`
    ).addTo(groups.aps);
  }
}

function escapeHtml(s) {
  return String(s)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

async function control(action) {
  await fetch(`/api/control/${action}`, { method: "POST" });
}

function connect() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${proto}//${location.host}/ws`);

  ws.onmessage = ev => {
    try { render(JSON.parse(ev.data)); } catch (e) { console.error(e); }
  };

  ws.onclose = () => setTimeout(connect, 1200);
}

connect();
