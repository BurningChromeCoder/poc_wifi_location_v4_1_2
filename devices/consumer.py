from __future__ import annotations

from config import CFG
from models import LocateResult, ScanAP, XY
from road_network import RoadWalker


class ConsumerDevice:
    kind = "consumer"

    def __init__(self, device_id, radio, backend, walker: RoadWalker):
        self.device_id = device_id
        self.radio = radio
        self.backend = backend
        self.walker = walker

        self.real_xy = walker.xy
        self.estimated_xy: XY | None = None

        self.last_result: LocateResult | None = None
        self.last_query_ts = -1e9
        self.last_fingerprint: set[str] = set()

        self.scans = 0
        self.backend_queries = 0
        self.cache_reuses = 0
        self.located = 0
        self.lost_events = 0
        self.recovered_events = 0
        self.online = True

        self.estimated_history: list[XY | None] = []
        self.real_history: list[XY] = [self.real_xy]
        self.was_located = False

    def _fingerprint(self, scan: list[ScanAP]) -> set[str]:
        return {ap.bssid for ap in scan[:CFG.batch_size]}

    def _can_reuse_cache(self, fp: set[str], timestamp: float) -> bool:
        if self.last_result is None or self.last_result.position_xy is None:
            return False
        if timestamp - self.last_query_ts > CFG.location_cache_ttl_s:
            return False
        if not fp or not self.last_fingerprint:
            return False

        inter = len(fp & self.last_fingerprint)
        union = len(fp | self.last_fingerprint)
        jaccard = inter / union if union else 0.0
        return jaccard >= CFG.location_cache_jaccard

    def step(self, timestamp: float, step_no: int) -> None:
        self.real_xy = self.walker.step()
        self.real_history.append(self.real_xy)
        self.real_history = self.real_history[-CFG.trail_points:]

        self.online = self.walker.rng.random() > 0.01
        if not self.online:
            return

        scan = self.radio.scan(
            self.real_xy,
            observer_kind="consumer",
            current_step=step_no,
        )
        self.scans += 1
        fp = self._fingerprint(scan)

        if self._can_reuse_cache(fp, timestamp):
            self.cache_reuses += 1
            self.backend.cache_served += 1
            self.last_result = LocateResult(
                position_xy=self.last_result.position_xy,
                confidence=max(0.0, self.last_result.confidence - 0.025),
                accuracy_m=self.last_result.accuracy_m + 5.0,
                matched=self.last_result.matched,
                usable=self.last_result.usable,
                total=self.last_result.total,
                unknown_bssids=[],
                mobile_bssids=[],
                source="cache",
            )
        else:
            result = self.backend.locate(scan)
            self.backend_queries += 1
            self.last_query_ts = timestamp
            self.last_fingerprint = fp
            self.last_result = result

            if result.position_xy is not None:
                unknown_set = set(result.unknown_bssids)
                unknown_scan = [
                    ap for ap in scan[:CFG.batch_size]
                    if ap.bssid in unknown_set
                ]
                if unknown_scan:
                    self.backend.ingest_weak(
                        device_id=self.device_id,
                        unknown_scan=unknown_scan,
                        inferred_xy=result.position_xy,
                        confidence=result.confidence,
                        accuracy_m=result.accuracy_m,
                        timestamp=timestamp,
                    )

        now_located = bool(self.last_result and self.last_result.position_xy is not None)

        if now_located:
            self.estimated_xy = self.last_result.position_xy
            self.located += 1
            self.estimated_history.append(self.estimated_xy)
        else:
            # No se inventa movimiento por dead reckoning.
            self.estimated_xy = None
            self.estimated_history.append(None)

        self.estimated_history = self.estimated_history[-CFG.trail_points:]

        if self.was_located and not now_located:
            self.lost_events += 1
            self.backend.event(f"{self.device_id} perdió posición al entrar en zona sin anclas suficientes")
        elif (not self.was_located) and now_located:
            self.recovered_events += 1
            self.backend.event(f"{self.device_id} recuperó posición desde el mapa backend")

        self.was_located = now_located

    def display_position_xy(self) -> XY:
        # Sólo para agregación de celda/UI.
        return self.estimated_xy if self.estimated_xy is not None else self.real_xy
