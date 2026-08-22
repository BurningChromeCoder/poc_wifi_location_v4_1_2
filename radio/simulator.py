from __future__ import annotations

import math
import random
from dataclasses import dataclass
from collections import defaultdict

from config import CFG
from geo import clamp_to_area, distance
from models import ScanAP, XY


@dataclass
class SimulatedAP:
    bssid: str
    ssid: str
    position_xy: XY
    mobile: bool = False
    active: bool = True
    appeared_step: int = 0


class RadioEnvironment:
    """
    RF sintética pero con optimización espacial.

    La simulación NO pretende afirmar precisión RF real.
    Sí representa:
    - AP fijos;
    - hotspots móviles;
    - RSSI dependiente de distancia;
    - ruido;
    - GPS ruidoso;
    - AP que aparecen después.
    """

    def __init__(self, seed: int = CFG.seed):
        self.rng = random.Random(seed)
        self.aps: dict[str, SimulatedAP] = {}
        self._buckets: dict[tuple[int, int], set[str]] = defaultdict(set)
        self._build()

    def _build(self) -> None:
        for i in range(CFG.num_fixed_aps):
            self._insert_ap(
                SimulatedAP(
                    bssid=self._make_bssid(i),
                    ssid=f"AP_{i:04d}",
                    position_xy=self.random_position(),
                    mobile=False,
                )
            )

        offset = CFG.num_fixed_aps
        for i in range(CFG.num_mobile_aps):
            self._insert_ap(
                SimulatedAP(
                    bssid=self._make_bssid(offset + i),
                    ssid=f"HOTSPOT_{i:03d}",
                    position_xy=self.random_position(),
                    mobile=True,
                )
            )

    @staticmethod
    def _make_bssid(i: int) -> str:
        return f"02:FA:CE:{(i >> 16) & 0xFF:02X}:{(i >> 8) & 0xFF:02X}:{i & 0xFF:02X}"

    def random_position(self) -> XY:
        return XY(
            self.rng.uniform(-CFG.width_m / 2, CFG.width_m / 2),
            self.rng.uniform(-CFG.height_m / 2, CFG.height_m / 2),
        )

    def _bucket_key(self, p: XY) -> tuple[int, int]:
        b = CFG.radio_bucket_m
        return (math.floor(p.x / b), math.floor(p.y / b))

    def _insert_ap(self, ap: SimulatedAP) -> None:
        self.aps[ap.bssid] = ap
        self._buckets[self._bucket_key(ap.position_xy)].add(ap.bssid)

    def _move_ap(self, ap: SimulatedAP, new_pos: XY) -> None:
        old_key = self._bucket_key(ap.position_xy)
        new_key = self._bucket_key(new_pos)
        if old_key != new_key:
            self._buckets[old_key].discard(ap.bssid)
            self._buckets[new_key].add(ap.bssid)
        ap.position_xy = new_pos

    def add_late_fixed_aps(
        self,
        count: int = CFG.late_fixed_aps,
        appeared_step: int = 0,
        centers: list[XY] | None = None,
    ) -> list[str]:
        base = len(self.aps) + 1000
        created = []
        for i in range(count):
            bssid = self._make_bssid(base + i)
            if centers:
                c = centers[i % len(centers)]
                pos = clamp_to_area(
                    XY(
                        c.x + self.rng.gauss(0, 95),
                        c.y + self.rng.gauss(0, 95),
                    )
                )
            else:
                pos = self.random_position()

            ap = SimulatedAP(
                bssid=bssid,
                ssid=f"LATE_AP_{i:03d}",
                position_xy=pos,
                mobile=False,
                appeared_step=appeared_step,
            )
            self._insert_ap(ap)
            created.append(bssid)
        return created

    def advance_mobile_aps(self) -> None:
        for ap in list(self.aps.values()):
            if not ap.mobile or not ap.active:
                continue
            new_pos = clamp_to_area(
                XY(
                    ap.position_xy.x + self.rng.gauss(0, 70),
                    ap.position_xy.y + self.rng.gauss(0, 70),
                )
            )
            self._move_ap(ap, new_pos)

    def noisy_gps(self, real_xy: XY) -> XY:
        return XY(
            real_xy.x + self.rng.gauss(0, CFG.gps_sigma_m),
            real_xy.y + self.rng.gauss(0, CFG.gps_sigma_m),
        )

    def _rssi(self, d: float) -> float:
        d = max(d, 1.0)
        return -34.0 - 20.0 * math.log10(d) + self.rng.gauss(
            0, CFG.radio_noise_sigma_db
        )

    def scan(
        self,
        position_xy: XY,
        observer_kind: str = "consumer",
        current_step: int = 0,
    ) -> list[ScanAP]:
        b = CFG.radio_bucket_m
        reach = int(math.ceil(CFG.wifi_range_m / b)) + 1
        bx, by = self._bucket_key(position_xy)

        candidates: set[str] = set()
        for dx in range(-reach, reach + 1):
            for dy in range(-reach, reach + 1):
                candidates.update(self._buckets.get((bx + dx, by + dy), set()))

        result = []
        for bssid in candidates:
            ap = self.aps[bssid]
            if not ap.active:
                continue

            # Los AP tardíos quedan temporalmente fuera del relevamiento Mapper.
            # Representa una zona que todavía no fue remapeada por nodos GPS.
            # Los consumers sí pueden observarlos y aportar weak labels.
            if (
                observer_kind == "mapper"
                and ap.appeared_step > 0
                and current_step < ap.appeared_step + CFG.late_mapper_grace_steps
            ):
                continue
            d = distance(position_xy, ap.position_xy)
            if d <= CFG.wifi_range_m:
                result.append(
                    ScanAP(
                        bssid=ap.bssid,
                        ssid=ap.ssid,
                        rssi=self._rssi(d),
                    )
                )

        result.sort(key=lambda a: a.rssi, reverse=True)
        return result
