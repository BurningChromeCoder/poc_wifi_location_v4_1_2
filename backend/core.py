from __future__ import annotations

import math
import statistics
from collections import defaultdict

from config import CFG
from geo import distance
from models import APRecord, LocateResult, Observation, ScanAP, XY


def rssi_weight(rssi: float) -> float:
    # Más peso a las observaciones cercanas sin hacer que una sola domine.
    return max(0.001, 10 ** ((rssi + 100.0) / 18.0))


def weighted_centroid(items: list[tuple[XY, float]]) -> XY:
    total = sum(w for _, w in items)
    return XY(
        sum(p.x * w for p, w in items) / total,
        sum(p.y * w for p, w in items) / total,
    )


def spread(positions: list[XY]) -> float:
    if len(positions) < 2:
        return 0.0
    center = XY(
        statistics.fmean(p.x for p in positions),
        statistics.fmean(p.y for p in positions),
    )
    return statistics.fmean(distance(p, center) for p in positions)


class Backend:
    def __init__(self):
        self.records: dict[str, APRecord] = {}
        self.observations: dict[str, list[Observation]] = defaultdict(list)

        self.query_count = 0
        self.cache_served = 0
        self.request_bytes = 0
        self.response_bytes = 0
        self.weak_labels_received = 0
        self.weak_promotions = 0
        self.mobile_rejections = 0

        self.last_events: list[str] = []

    def event(self, text: str) -> None:
        self.last_events.append(text)
        self.last_events = self.last_events[-18:]

    def _record(self, bssid: str, ssid: str = "") -> APRecord:
        rec = self.records.get(bssid)
        if rec is None:
            rec = APRecord(bssid=bssid, ssid=ssid)
            self.records[bssid] = rec
        elif ssid and not rec.ssid:
            rec.ssid = ssid
        return rec

    def ingest_mapper(
        self,
        device_id: str,
        gps_xy: XY,
        scan: list[ScanAP],
        timestamp: float,
    ) -> None:
        for ap in scan:
            obs = Observation(
                bssid=ap.bssid,
                ssid=ap.ssid,
                rssi=ap.rssi,
                timestamp=timestamp,
                device_id=device_id,
                source_kind="gps",
                position_xy=gps_xy,
                accuracy_m=CFG.gps_sigma_m * 2.0,
                confidence=0.94,
            )
            self.observations[ap.bssid].append(obs)

            rec = self._record(ap.bssid, ap.ssid)
            was = rec.status
            rec.strong_observations += 1
            rec.independent_devices.add(device_id)
            rec.last_seen = timestamp
            rec.last_strong_seen = timestamp
            rec.recent_positions.append(gps_xy)
            rec.recent_positions = rec.recent_positions[-100:]

            self._rebuild(ap.bssid)
            if was != "trusted" and rec.status == "trusted":
                self.event(f"{ap.bssid} promovido a trusted por GPS")

    def ingest_weak(
        self,
        device_id: str,
        unknown_scan: list[ScanAP],
        inferred_xy: XY,
        confidence: float,
        accuracy_m: float,
        timestamp: float,
    ) -> None:
        if confidence < CFG.weak_min_position_confidence:
            return
        if accuracy_m > CFG.weak_max_position_accuracy_m:
            return

        for ap in unknown_scan:
            self.weak_labels_received += 1
            obs = Observation(
                bssid=ap.bssid,
                ssid=ap.ssid,
                rssi=ap.rssi,
                timestamp=timestamp,
                device_id=device_id,
                source_kind="inferred",
                position_xy=inferred_xy,
                accuracy_m=accuracy_m,
                confidence=confidence,
            )
            self.observations[ap.bssid].append(obs)

            rec = self._record(ap.bssid, ap.ssid)
            was = rec.status
            rec.weak_observations += 1
            rec.independent_devices.add(device_id)
            rec.last_seen = timestamp
            rec.recent_positions.append(inferred_xy)
            rec.recent_positions = rec.recent_positions[-100:]

            self._rebuild(ap.bssid)
            if was != "trusted" and rec.status == "trusted":
                self.weak_promotions += 1
                self.event(f"{ap.bssid} promoted weak→trusted")

    def _rebuild(self, bssid: str) -> None:
        obs = self.observations[bssid]
        rec = self.records[bssid]

        recent_obs = obs[-180:]

        # IMPORTANTE:
        # un AP fijo puede verse desde muchos puntos separados ~190 m.
        # Por eso NO se usa la dispersión de todos los observers.
        # Para movilidad usamos sólo observaciones de señal muy fuerte,
        # que deberían ocurrir físicamente cerca del AP.
        near_positions = [
            o.position_xy for o in recent_obs
            if o.source_kind == "gps" and o.rssi >= -68.0
        ]

        if rec.status == "mobile":
            display = near_positions or [o.position_xy for o in recent_obs]
            rec.position_xy = XY(
                statistics.fmean(p.x for p in display),
                statistics.fmean(p.y for p in display),
            )
            rec.confidence = 0.0
            return

        if (
            len(near_positions) >= CFG.mobile_min_observations
            and spread(near_positions) >= CFG.mobile_spread_threshold_m
        ):
            self.mobile_rejections += 1
            self.event(f"{bssid} marcado mobile: señales fuertes incompatibles con AP fijo")
            rec.status = "mobile"
            rec.position_xy = XY(
                statistics.fmean(p.x for p in near_positions),
                statistics.fmean(p.y for p in near_positions),
            )
            rec.confidence = 0.0
            return

        strong = [o for o in obs if o.source_kind == "gps"]
        weak = [o for o in obs if o.source_kind == "inferred"]

        if len(strong) >= CFG.min_mapper_observations_for_trust:
            rec.position_xy = weighted_centroid([
                (
                    o.position_xy,
                    rssi_weight(o.rssi) / max(o.accuracy_m, 1.0)
                )
                for o in strong[-60:]
            ])
            rec.status = "trusted"
            rec.confidence = min(0.995, 0.80 + 0.025 * len(strong))
            return

        weak_devices = {o.device_id for o in weak}
        weak_positions = [o.position_xy for o in weak]
        weak_spread = spread(weak_positions)

        if (
            len(weak) >= CFG.weak_min_observations
            and len(weak_devices) >= CFG.weak_min_devices
            and weak_spread <= CFG.weak_max_spread_m
        ):
            rec.position_xy = weighted_centroid([
                (
                    o.position_xy,
                    rssi_weight(o.rssi)
                    * max(0.1, o.confidence)
                    / max(o.accuracy_m, 1.0)
                )
                for o in weak[-60:]
            ])
            rec.status = "trusted"
            rec.confidence = min(
                0.84,
                0.42 + 0.035 * len(weak) + 0.025 * len(weak_devices),
            )
            return

        rec.status = "candidate"
        if weak:
            rec.position_xy = weighted_centroid([
                (o.position_xy, rssi_weight(o.rssi))
                for o in weak[-40:]
            ])
            rec.confidence = min(0.45, 0.06 * len(weak))

    def locate(self, scan: list[ScanAP]) -> LocateResult:
        self.query_count += 1
        batch = scan[:CFG.batch_size]

        self.request_bytes += 28 + sum(24 + len(ap.ssid) for ap in batch)

        anchors: list[tuple[XY, float]] = []
        unknown: list[str] = []
        mobile: list[str] = []
        matched = 0

        for ap in batch:
            rec = self.records.get(ap.bssid)
            if rec is None or rec.status == "candidate":
                unknown.append(ap.bssid)
                continue
            if rec.status == "mobile":
                mobile.append(ap.bssid)
                continue
            if rec.status == "trusted" and rec.position_xy is not None:
                matched += 1
                anchors.append(
                    (rec.position_xy, rssi_weight(ap.rssi) * rec.confidence)
                )

        if len(anchors) < CFG.min_anchors_to_locate:
            self.response_bytes += 56
            return LocateResult(
                position_xy=None,
                confidence=0.0,
                accuracy_m=9999.0,
                matched=matched,
                usable=len(anchors),
                total=len(batch),
                unknown_bssids=unknown,
                mobile_bssids=mobile,
            )

        pos = weighted_centroid(anchors)
        n = len(anchors)
        anchor_spread = spread([p for p, _ in anchors])

        confidence = min(
            0.98,
            0.27
            + 0.12 * min(n, 5)
            + 0.10 * min(1.0, sum(w for _, w in anchors) / 15.0),
        )
        accuracy = max(
            11.0,
            82.0 / math.sqrt(max(n, 1)) + 0.08 * anchor_spread,
        )

        # Si la solución es demasiado débil, se devuelve como "sin posición".
        if (
            confidence < CFG.min_location_confidence
            or accuracy > CFG.max_location_accuracy_m
        ):
            self.response_bytes += 64
            return LocateResult(
                position_xy=None,
                confidence=confidence,
                accuracy_m=accuracy,
                matched=matched,
                usable=n,
                total=len(batch),
                unknown_bssids=unknown,
                mobile_bssids=mobile,
            )

        self.response_bytes += 88 + 7 * (len(unknown) + len(mobile) + matched)
        return LocateResult(
            position_xy=pos,
            confidence=confidence,
            accuracy_m=accuracy,
            matched=matched,
            usable=n,
            total=len(batch),
            unknown_bssids=unknown,
            mobile_bssids=mobile,
        )

    def summary(self) -> dict:
        counts = defaultdict(int)
        for rec in self.records.values():
            counts[rec.status] += 1

        return {
            "records_total": len(self.records),
            "trusted": counts["trusted"],
            "candidate": counts["candidate"],
            "mobile": counts["mobile"],
            "queries": self.query_count,
            "cache_served": self.cache_served,
            "request_bytes": self.request_bytes,
            "response_bytes": self.response_bytes,
            "weak_labels_received": self.weak_labels_received,
            "weak_promotions": self.weak_promotions,
            "mobile_rejections": self.mobile_rejections,
            "events": list(reversed(self.last_events[-12:])),
        }
