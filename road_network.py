from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Hashable

from config import CFG
from geo import clamp_to_area, distance, geo_to_xy
from models import Geo, XY


BASE = Path(__file__).resolve().parent
OSM_CACHE = BASE / "data" / "osm_roads.json"


@dataclass
class RoadNode:
    key: Hashable
    xy: XY


class RoadNetwork:
    """
    Red vial para movimiento de dispositivos.

    Prioridad:
      1) cache OSM real descargada por fetch_osm_roads.py;
      2) grid urbana sintética rotada como fallback.

    El algoritmo de geolocalización NO depende de la red vial.
    Sólo controla el movimiento del mundo simulado.
    """

    def __init__(self, seed: int = CFG.seed + 321):
        self.rng = random.Random(seed)
        self.nodes: dict[Hashable, RoadNode] = {}
        self.neighbors: dict[Hashable, list[Hashable]] = {}
        self.source = "synthetic"
        self.load_error: str | None = None
        self.osm_node_count = 0

        if not self._build_from_osm_cache():
            self._build_synthetic()

    def _build_from_osm_cache(self) -> bool:
        if not OSM_CACHE.exists():
            self.load_error = f"cache OSM inexistente: {OSM_CACHE}"
            return False

        try:
            payload = json.loads(OSM_CACHE.read_text(encoding="utf-8"))

            raw_nodes = {
                int(e["id"]): e
                for e in payload.get("elements", [])
                if e.get("type") == "node"
                and "lat" in e
                and "lon" in e
            }

            ways = [
                e for e in payload.get("elements", [])
                if e.get("type") == "way"
                and e.get("nodes")
            ]

            adjacency: dict[int, set[int]] = {}

            for way in ways:
                refs = [int(x) for x in way.get("nodes", [])]
                for a, b in zip(refs, refs[1:]):
                    if a not in raw_nodes or b not in raw_nodes:
                        continue
                    adjacency.setdefault(a, set()).add(b)
                    adjacency.setdefault(b, set()).add(a)

            # Descartar nodos aislados y convertir lat/lon a x/y locales.
            for node_id, ns in adjacency.items():
                if not ns:
                    continue
                raw = raw_nodes[node_id]
                xy = geo_to_xy(Geo(float(raw["lat"]), float(raw["lon"])))

                if (
                    -CFG.width_m/2 - 350 <= xy.x <= CFG.width_m/2 + 350
                    and -CFG.height_m/2 - 350 <= xy.y <= CFG.height_m/2 + 350
                ):
                    self.nodes[node_id] = RoadNode(node_id, xy)

            for node_id in list(self.nodes):
                valid = [
                    n for n in adjacency.get(node_id, set())
                    if n in self.nodes
                ]
                if valid:
                    self.neighbors[node_id] = valid

            # Eliminar nodos que perdieron todas sus conexiones al filtrar bbox.
            self.nodes = {
                k: n for k, n in self.nodes.items()
                if k in self.neighbors and self.neighbors[k]
            }
            self.neighbors = {
                k: [n for n in ns if n in self.nodes]
                for k, ns in self.neighbors.items()
                if k in self.nodes
            }

            if len(self.nodes) < 100:
                count = len(self.nodes)
                self.nodes.clear()
                self.neighbors.clear()
                self.load_error = (
                    f"cache OSM parseada pero sólo quedaron {count} nodos conectados"
                )
                return False

            self.source = "osm"
            self.osm_node_count = len(self.nodes)
            self.load_error = None
            return True

        except Exception as exc:
            self.nodes.clear()
            self.neighbors.clear()
            self.load_error = f"{type(exc).__name__}: {exc}"
            return False

    @staticmethod
    def _rotate(x: float, y: float) -> XY:
        a = math.radians(CFG.road_rotation_deg)
        ca, sa = math.cos(a), math.sin(a)
        return XY(x * ca - y * sa, x * sa + y * ca)

    def _build_synthetic(self) -> None:
        self.source = "synthetic"
        s = CFG.road_spacing_m
        nx = int(CFG.width_m / s / 2) + 2
        ny = int(CFG.height_m / s / 2) + 2

        for ix in range(-nx, nx + 1):
            for iy in range(-ny, ny + 1):
                p = self._rotate(ix * s, iy * s)
                if (
                    -CFG.width_m/2 <= p.x <= CFG.width_m/2
                    and -CFG.height_m/2 <= p.y <= CFG.height_m/2
                ):
                    key = (ix, iy)
                    self.nodes[key] = RoadNode(key, p)

        for key in self.nodes:
            ix, iy = key
            ns = []
            for k in ((ix+1, iy), (ix-1, iy), (ix, iy+1), (ix, iy-1)):
                if k in self.nodes:
                    ns.append(k)
            self.neighbors[key] = ns

    def nearest_node(self, xy: XY) -> Hashable:
        return min(
            self.nodes,
            key=lambda k: distance(self.nodes[k].xy, xy)
        )

    def central_node(self) -> Hashable:
        return self.nearest_node(XY(0.0, 0.0))

    def random_node(self, peripheral_bias: bool = False) -> Hashable:
        keys = list(self.nodes)

        if not peripheral_bias:
            return self.rng.choice(keys)

        threshold = min(CFG.width_m, CFG.height_m) * 0.27
        candidates = [
            k for k in keys
            if math.hypot(
                self.nodes[k].xy.x,
                self.nodes[k].xy.y,
            ) >= threshold
        ]

        return self.rng.choice(candidates or keys)

    def far_target(self, from_key: Hashable) -> Hashable:
        origin = self.nodes[from_key].xy
        threshold = min(CFG.width_m, CFG.height_m) * 0.42

        candidates = [
            k for k, node in self.nodes.items()
            if distance(origin, node.xy) >= threshold
        ]

        return self.rng.choice(candidates or list(self.nodes))

    def route_step_choice(
        self,
        current: Hashable,
        target: Hashable,
        previous: Hashable | None,
    ) -> Hashable:
        ns = list(self.neighbors.get(current, []))
        if not ns:
            return current

        if previous in ns and len(ns) > 1:
            ns.remove(previous)

        target_xy = self.nodes[target].xy

        # En OSM puede haber cul-de-sacs y calles curvas:
        # un pequeño componente aleatorio evita ciclos deterministas.
        if self.rng.random() < 0.84:
            return min(
                ns,
                key=lambda k: distance(self.nodes[k].xy, target_xy)
            )

        return self.rng.choice(ns)


class RoadWalker:
    def __init__(
        self,
        network: RoadNetwork,
        start_key: Hashable,
        speed_m: float,
        seed: int,
    ):
        self.network = network
        self.rng = random.Random(seed)

        self.current_key = start_key
        self.previous_key: Hashable | None = None

        self.target_key = network.far_target(start_key)
        self.next_key = self._pick_next()

        self.xy = network.nodes[start_key].xy
        self.speed_m = speed_m

    def _pick_next(self):
        ns = self.network.neighbors.get(self.current_key, [])
        return self.rng.choice(ns) if ns else self.current_key

    def set_far_target(self):
        self.target_key = self.network.far_target(self.current_key)

    def step(self) -> XY:
        remaining = self.speed_m
        safety = 0

        while remaining > 0 and safety < 20:
            safety += 1

            target_xy = self.network.nodes[self.next_key].xy
            d = distance(self.xy, target_xy)

            if d <= max(remaining, 0.001):
                self.xy = target_xy
                remaining -= d

                self.previous_key = self.current_key
                self.current_key = self.next_key

                if (
                    self.current_key == self.target_key
                    or self.rng.random() < 0.01
                ):
                    self.set_far_target()

                self.next_key = self.network.route_step_choice(
                    self.current_key,
                    self.target_key,
                    self.previous_key,
                )

                if self.next_key == self.current_key:
                    self.set_far_target()
                    self.next_key = self._pick_next()
                    if self.next_key == self.current_key:
                        break

                continue

            ratio = remaining / max(d, 0.001)

            self.xy = clamp_to_area(
                XY(
                    self.xy.x + (target_xy.x - self.xy.x) * ratio,
                    self.xy.y + (target_xy.y - self.xy.y) * ratio,
                )
            )
            remaining = 0

        return self.xy
