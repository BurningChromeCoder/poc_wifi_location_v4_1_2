from __future__ import annotations

from config import CFG
from models import XY
from road_network import RoadWalker


class MapperDevice:
    kind = "mapper"

    def __init__(self, device_id, radio, backend, walker: RoadWalker):
        self.device_id = device_id
        self.radio = radio
        self.backend = backend
        self.walker = walker

        self.real_xy = walker.xy
        self.gps_xy = walker.xy
        self.scans = 0
        self.aps_uploaded = 0
        self.online = True
        self.history: list[XY] = [self.gps_xy]

    def step(self, timestamp: float, step_no: int) -> None:
        self.real_xy = self.walker.step()

        # Jitter/offline breve.
        self.online = self.walker.rng.random() > 0.015
        if not self.online:
            return

        self.gps_xy = self.radio.noisy_gps(self.real_xy)
        self.history.append(self.gps_xy)
        self.history = self.history[-CFG.trail_points:]

        scan = self.radio.scan(
            self.real_xy,
            observer_kind="mapper",
            current_step=step_no,
        )
        self.backend.ingest_mapper(
            device_id=self.device_id,
            gps_xy=self.gps_xy,
            scan=scan,
            timestamp=timestamp,
        )
        self.scans += 1
        self.aps_uploaded += len(scan)

    def display_position_xy(self) -> XY:
        return self.gps_xy
