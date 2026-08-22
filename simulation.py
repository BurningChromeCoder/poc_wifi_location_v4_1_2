from __future__ import annotations

import random
import threading
from statistics import fmean

from backend.cells import CellEngine
from backend.core import Backend
from config import CFG
from devices.consumer import ConsumerDevice
from devices.mapper import MapperDevice
from geo import distance, xy_to_geo
from radio.simulator import RadioEnvironment
from road_network import RoadNetwork, RoadWalker


class Simulation:
    def __init__(self):
        self.lock = threading.RLock()
        self.paused = False
        self._init_world()

    def _init_world(self):
        self.rng = random.Random(CFG.seed + 999)
        self.radio = RadioEnvironment(CFG.seed)
        self.backend = Backend()
        self.cell_engine = CellEngine()
        self.roads = RoadNetwork(CFG.seed + 77)

        self.step_no = 0
        self.timestamp = 1_787_420_000.0
        self.late_aps_added = False

        # ---------------------------------------------------------
        # 20 MAPPERS
        # Arrancan concentrados cerca del centro.
        # Se dispersan siguiendo calles hacia objetivos lejanos.
        # ---------------------------------------------------------
        center_key = self.roads.central_node()
        center_neighbors = [center_key] + self.roads.neighbors[center_key]

        self.mappers = []
        for i in range(CFG.num_mappers):
            start_key = center_neighbors[i % len(center_neighbors)]
            walker = RoadWalker(
                self.roads,
                start_key,
                CFG.mapper_speed_m_per_step,
                CFG.seed + 1000 + i,
            )
            walker.set_far_target()

            self.mappers.append(
                MapperDevice(
                    f"mapper-{i+1:02d}",
                    self.radio,
                    self.backend,
                    walker,
                )
            )

        # ---------------------------------------------------------
        # 50 CONSUMERS
        # 65% arranca deliberadamente lejos del centro para que
        # existan zonas que al principio todavía no fueron mapeadas.
        # ---------------------------------------------------------
        self.consumers = []
        peripheral_count = int(CFG.num_consumers * 0.65)

        for i in range(CFG.num_consumers):
            start_key = self.roads.random_node(
                peripheral_bias=(i < peripheral_count)
            )

            walker = RoadWalker(
                self.roads,
                start_key,
                CFG.consumer_speed_m_per_step,
                CFG.seed + 2000 + i,
            )

            self.consumers.append(
                ConsumerDevice(
                    f"consumer-{i+1:02d}",
                    self.radio,
                    self.backend,
                    walker,
                )
            )

    @property
    def devices(self):
        return [*self.mappers, *self.consumers]

    def reset(self):
        with self.lock:
            self._init_world()

    def step(self):
        with self.lock:
            if self.paused:
                return

            self.step_no += 1
            self.timestamp += CFG.simulated_seconds_per_step

            if self.step_no % 8 == 0:
                self.radio.advance_mobile_aps()

            # AP nuevos posteriores al relevamiento inicial.
            if (
                not self.late_aps_added
                and self.step_no >= CFG.late_ap_step
            ):
                centers = [c.real_xy for c in self.consumers[::10]]
                created = self.radio.add_late_fixed_aps(
                    appeared_step=self.step_no,
                    centers=centers,
                )
                self.late_aps_added = True
                self.backend.event(
                    f"EVENTO: aparecieron {len(created)} AP nuevos después del mapeo inicial"
                )

            for m in self.mappers:
                m.step(self.timestamp, self.step_no)

            for c in self.consumers:
                c.step(self.timestamp, self.step_no)

    def _device_payloads(self):
        out = []
        mapper_positions = [m.gps_xy for m in self.mappers]

        # -----------------------------
        # Mappers
        # -----------------------------
        for m in self.mappers:
            g = xy_to_geo(m.gps_xy)

            trail = []
            for point in m.history[-CFG.trail_points:]:
                gg = xy_to_geo(point)
                trail.append([gg.lat, gg.lon])

            out.append({
                "id": m.device_id,
                "kind": "mapper",
                "lat": g.lat,
                "lon": g.lon,
                "online": m.online,
                "scans": m.scans,
                "trail": trail,
            })

        # -----------------------------
        # Consumers
        # -----------------------------
        for c in self.consumers:
            real_geo = xy_to_geo(c.real_xy)
            result = c.last_result

            located = bool(
                result
                and result.position_xy is not None
                and c.estimated_xy is not None
            )

            estimated_geo = None
            nearest_mapper_m = None

            if located:
                estimated_geo = xy_to_geo(c.estimated_xy)

                nearest_mapper_m = (
                    min(distance(c.estimated_xy, mp) for mp in mapper_positions)
                    if mapper_positions
                    else None
                )

                if result.source == "cache":
                    mode = "cache"
                elif (
                    nearest_mapper_m is not None
                    and nearest_mapper_m >= CFG.stored_map_mapper_distance_m
                ):
                    # Caso buscado:
                    # mapper ya no está cerca, pero el backend conserva el mapa.
                    mode = "stored_map"
                else:
                    mode = "mapped_area"
            else:
                mode = "lost"

            estimated_trail = []
            for point in c.estimated_history[-CFG.trail_points:]:
                if point is None:
                    estimated_trail.append(None)
                else:
                    gg = xy_to_geo(point)
                    estimated_trail.append([gg.lat, gg.lon])

            real_trail = []
            for point in c.real_history[-CFG.trail_points:]:
                gg = xy_to_geo(point)
                real_trail.append([gg.lat, gg.lon])

            out.append({
                "id": c.device_id,
                "kind": "consumer",

                # Posición entregada por el backend.
                "lat": estimated_geo.lat if estimated_geo else None,
                "lon": estimated_geo.lon if estimated_geo else None,

                # Ground truth exclusivamente de evaluación/simulación.
                "real_lat": real_geo.lat,
                "real_lon": real_geo.lon,

                "online": c.online,
                "located": located,
                "confidence": round(result.confidence, 3) if result else 0.0,
                "accuracy_m": round(result.accuracy_m, 1) if result else None,
                "source": result.source if result else "none",
                "mode": mode,
                "matched": result.matched if result else 0,
                "cache_reuses": c.cache_reuses,
                "backend_queries": c.backend_queries,
                "nearest_mapper_m": (
                    round(nearest_mapper_m, 1)
                    if nearest_mapper_m is not None
                    else None
                ),
                "lost_events": c.lost_events,
                "recovered_events": c.recovered_events,
                "trail": estimated_trail,
                "real_trail": real_trail,
            })

        return out

    def _ap_payloads(self):
        priority = {"mobile": 0, "candidate": 1, "trusted": 2}
        records = [
            rec for rec in self.backend.records.values()
            if rec.position_xy is not None
        ]

        records.sort(
            key=lambda r: (priority.get(r.status, 9), -r.last_seen)
        )
        records = records[:CFG.max_ap_markers]

        out = []
        for rec in records:
            g = xy_to_geo(rec.position_xy)
            out.append({
                "bssid": rec.bssid,
                "ssid": rec.ssid,
                "status": rec.status,
                "lat": g.lat,
                "lon": g.lon,
                "confidence": round(rec.confidence, 3),
                "strong": rec.strong_observations,
                "weak": rec.weak_observations,
            })
        return out

    def state(self):
        with self.lock:
            backend_summary = self.backend.summary()

            errors = []
            located_now = 0

            for c in self.consumers:
                if (
                    c.last_result
                    and c.last_result.position_xy is not None
                    and c.estimated_xy is not None
                ):
                    located_now += 1
                    errors.append(distance(c.real_xy, c.estimated_xy))

            p50 = None
            p90 = None

            if errors:
                ordered = sorted(errors)
                p50 = ordered[int((len(ordered)-1) * 0.50)]
                p90 = ordered[int((len(ordered)-1) * 0.90)]

            cells = self.cell_engine.build(
                self.backend,
                self.devices,
                self.timestamp,
            )

            covered_cells = sum(
                1 for cell in cells
                if cell["trusted"] >= CFG.cell_min_trusted_aps
            )

            knowledge_cells = len(cells)

            cache_reuses = sum(c.cache_reuses for c in self.consumers)
            consumer_queries = sum(c.backend_queries for c in self.consumers)

            cache_hit = (
                cache_reuses / (cache_reuses + consumer_queries)
                if cache_reuses + consumer_queries
                else 0.0
            )

            total_bytes = (
                backend_summary["request_bytes"]
                + backend_summary["response_bytes"]
            )

            payloads = self._device_payloads()
            consumer_payloads = [
                d for d in payloads
                if d["kind"] == "consumer"
            ]

            stored_map_now = sum(
                1 for d in consumer_payloads
                if d["mode"] == "stored_map"
            )

            lost_now = sum(
                1 for d in consumer_payloads
                if d["mode"] == "lost"
            )

            total_loss_events = sum(
                c.lost_events for c in self.consumers
            )

            total_recoveries = sum(
                c.recovered_events for c in self.consumers
            )

            return {
                "meta": {
                    "step": self.step_no,
                    "sim_time": self.timestamp,
                    "paused": self.paused,
                    "late_aps_added": self.late_aps_added,
                    "road_source": self.roads.source,
                    "road_error": self.roads.load_error,
                    "osm_nodes": self.roads.osm_node_count,
                    "center": {
                        "lat": CFG.center_lat,
                        "lon": CFG.center_lon,
                    },
                    "note": (
                        "Consumer real_lat/real_lon exists only "
                        "for simulation/debug evaluation."
                    ),
                },

                "metrics": {
                    **backend_summary,
                    "mappers": len(self.mappers),
                    "consumers": len(self.consumers),
                    "located_now": located_now,
                    "location_rate": round(
                        located_now / len(self.consumers), 3
                    ),
                    "error_mean_m": (
                        round(fmean(errors), 1)
                        if errors else None
                    ),
                    "error_p50_m": (
                        round(p50, 1)
                        if p50 is not None else None
                    ),
                    "error_p90_m": (
                        round(p90, 1)
                        if p90 is not None else None
                    ),
                    "cache_hit_rate": round(cache_hit, 3),
                    "total_traffic_kib": round(total_bytes / 1024, 1),

                    "knowledge_cells": knowledge_cells,
                    "covered_cells": covered_cells,
                    "cell_coverage_rate": (
                        round(covered_cells / knowledge_cells, 3)
                        if knowledge_cells else 0.0
                    ),

                    "stored_map_now": stored_map_now,
                    "lost_now": lost_now,
                    "loss_events": total_loss_events,
                    "recoveries": total_recoveries,
                },

                "devices": payloads,
                "aps": self._ap_payloads(),
                "cells": cells,
            }
