from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass(frozen=True)
class XY:
    x: float
    y: float


@dataclass(frozen=True)
class Geo:
    lat: float
    lon: float


@dataclass(frozen=True)
class ScanAP:
    bssid: str
    ssid: str
    rssi: float


@dataclass
class Observation:
    bssid: str
    ssid: str
    rssi: float
    timestamp: float
    device_id: str
    source_kind: str  # "gps" | "inferred"
    position_xy: XY
    accuracy_m: float
    confidence: float


@dataclass
class APRecord:
    bssid: str
    ssid: str = ""
    status: str = "candidate"  # candidate | trusted | mobile
    position_xy: Optional[XY] = None
    confidence: float = 0.0
    last_seen: float = 0.0
    last_strong_seen: float = 0.0
    strong_observations: int = 0
    weak_observations: int = 0
    independent_devices: set[str] = field(default_factory=set)
    recent_positions: list[XY] = field(default_factory=list)


@dataclass
class LocateResult:
    position_xy: Optional[XY]
    confidence: float
    accuracy_m: float
    matched: int
    usable: int
    total: int
    unknown_bssids: list[str]
    mobile_bssids: list[str]
    source: str = "backend"  # backend | cache
