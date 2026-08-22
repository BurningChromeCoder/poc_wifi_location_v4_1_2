from __future__ import annotations

from collections import defaultdict

from config import CFG
from geo import all_hexes_covering_area, hex_polygon_geo, xy_to_hex


class CellEngine:
    """
    Construye métricas espaciales agregadas sobre hexágonos locales.

    Las celdas NO participan en la localización del dispositivo.
    Son una capa de observabilidad / coverage del conocimiento del backend.
    """

    def __init__(self):
        self.cells = all_hexes_covering_area()

    def build(self, backend, devices, sim_time: float) -> list[dict]:
        ap_counts = defaultdict(lambda: {
            "trusted": 0, "candidate": 0, "mobile": 0,
            "last_mapper_seen": 0.0
        })
        dev_counts = defaultdict(lambda: {"mappers": 0, "consumers": 0})

        for rec in backend.records.values():
            if rec.position_xy is None:
                continue
            key = xy_to_hex(rec.position_xy)
            ap_counts[key][rec.status] += 1
            if rec.last_strong_seen:
                ap_counts[key]["last_mapper_seen"] = max(
                    ap_counts[key]["last_mapper_seen"],
                    rec.last_strong_seen
                )

        for d in devices:
            key = xy_to_hex(d.display_position_xy())
            if d.kind == "mapper":
                dev_counts[key]["mappers"] += 1
            else:
                dev_counts[key]["consumers"] += 1

        out = []
        for q, r in self.cells:
            a = ap_counts[(q, r)]
            d = dev_counts[(q, r)]

            trusted = a["trusted"]
            candidate = a["candidate"]
            mobile = a["mobile"]

            # Coverage visual: 0..1.
            coverage = min(1.0, trusted / max(CFG.cell_min_trusted_aps, 1))
            confidence = min(
                0.99,
                0.18
                + 0.16 * min(trusted, 4)
                - 0.05 * min(candidate, 3)
                - 0.08 * min(mobile, 2),
            ) if trusted else 0.05

            if trusted == 0 and candidate == 0 and mobile == 0:
                # IMPORTANTE: una celda no aparece sólo porque haya un dispositivo.
                # Sólo se dibuja cuando el backend realmente tiene conocimiento allí.
                continue

            out.append({
                "id": f"{q}:{r}",
                "q": q,
                "r": r,
                "polygon": hex_polygon_geo(q, r),
                "trusted": trusted,
                "candidate": candidate,
                "mobile": mobile,
                "mappers": d["mappers"],
                "consumers": d["consumers"],
                "coverage": round(max(0.0, coverage), 3),
                "confidence": round(max(0.0, confidence), 3),
                "last_mapper_age_s": round(
                    max(0.0, sim_time - a["last_mapper_seen"]), 1
                ) if a["last_mapper_seen"] else None,
                "fresh_mapping": bool(
                    a["last_mapper_seen"]
                    and sim_time - a["last_mapper_seen"] <= 45.0
                ),
            })

        return out
