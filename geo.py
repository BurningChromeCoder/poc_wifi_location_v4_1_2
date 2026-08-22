from __future__ import annotations

import math

from config import CFG
from models import Geo, XY

EARTH_R_M = 6_371_000.0


def geo_to_xy(p: Geo) -> XY:
    lat0 = math.radians(CFG.center_lat)
    x = math.radians(p.lon - CFG.center_lon) * EARTH_R_M * math.cos(lat0)
    y = math.radians(p.lat - CFG.center_lat) * EARTH_R_M
    return XY(x, y)


def xy_to_geo(p: XY) -> Geo:
    lat0 = math.radians(CFG.center_lat)
    lat = CFG.center_lat + math.degrees(p.y / EARTH_R_M)
    lon = CFG.center_lon + math.degrees(
        p.x / (EARTH_R_M * math.cos(lat0))
    )
    return Geo(lat, lon)


def distance(a: XY, b: XY) -> float:
    return math.hypot(a.x - b.x, a.y - b.y)


def clamp_to_area(p: XY) -> XY:
    hw = CFG.width_m / 2.0
    hh = CFG.height_m / 2.0
    return XY(
        min(max(p.x, -hw), hw),
        min(max(p.y, -hh), hh),
    )


# ---------------------------------------------------------
# Hex grid pointy-top.
# No dependency on H3: cells are local metric hexagons and
# are converted to lat/lon only for drawing over OpenStreetMap.
# ---------------------------------------------------------

def xy_to_hex(p: XY, radius: float = CFG.hex_radius_m) -> tuple[int, int]:
    qf = (math.sqrt(3) / 3 * p.x - 1 / 3 * p.y) / radius
    rf = (2 / 3 * p.y) / radius
    return _axial_round(qf, rf)


def _axial_round(q: float, r: float) -> tuple[int, int]:
    x = q
    z = r
    y = -x - z

    rx = round(x)
    ry = round(y)
    rz = round(z)

    x_diff = abs(rx - x)
    y_diff = abs(ry - y)
    z_diff = abs(rz - z)

    if x_diff > y_diff and x_diff > z_diff:
        rx = -ry - rz
    elif y_diff > z_diff:
        ry = -rx - rz
    else:
        rz = -rx - ry

    return int(rx), int(rz)


def hex_center(q: int, r: int, radius: float = CFG.hex_radius_m) -> XY:
    x = radius * math.sqrt(3) * (q + r / 2)
    y = radius * 3 / 2 * r
    return XY(x, y)


def hex_polygon_geo(q: int, r: int, radius: float = CFG.hex_radius_m) -> list[list[float]]:
    c = hex_center(q, r, radius)
    coords = []
    for i in range(6):
        angle = math.radians(60 * i - 30)
        p = XY(
            c.x + radius * math.cos(angle),
            c.y + radius * math.sin(angle),
        )
        g = xy_to_geo(p)
        coords.append([g.lat, g.lon])
    return coords


def all_hexes_covering_area() -> list[tuple[int, int]]:
    # Barrido suficientemente amplio y filtro por centro.
    radius = CFG.hex_radius_m
    max_q = int(CFG.width_m / (radius * 1.5)) + 8
    max_r = int(CFG.height_m / (radius * 1.5)) + 8

    hw = CFG.width_m / 2 + radius * 2
    hh = CFG.height_m / 2 + radius * 2
    cells = []

    for q in range(-max_q, max_q + 1):
        for r in range(-max_r, max_r + 1):
            c = hex_center(q, r, radius)
            if -hw <= c.x <= hw and -hh <= c.y <= hh:
                cells.append((q, r))
    return cells
