from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    # -----------------------------
    # Zona simulada (CABA)
    # -----------------------------
    center_lat: float = -34.6037
    center_lon: float = -58.3816
    width_m: float = 3200.0
    height_m: float = 3200.0

    # -----------------------------
    # Población
    # -----------------------------
    num_mappers: int = 20
    num_consumers: int = 50
    num_fixed_aps: int = 900
    num_mobile_aps: int = 60

    # AP que "aparecen" más tarde para probar weak learning.
    late_fixed_aps: int = 80
    late_ap_step: int = 80
    late_mapper_grace_steps: int = 55

    # -----------------------------
    # Radio / GPS
    # -----------------------------
    wifi_range_m: float = 190.0
    radio_noise_sigma_db: float = 3.8
    gps_sigma_m: float = 4.0

    # Spatial hash para no comparar todos los AP con todos los dispositivos.
    radio_bucket_m: float = 220.0

    # -----------------------------
    # Simulación
    # -----------------------------
    simulated_seconds_per_step: float = 5.0
    wall_seconds_per_step: float = 0.55
    mapper_step_sigma_m: float = 45.0
    consumer_step_sigma_m: float = 36.0

    # Movimiento sobre red de calles sintética (grid rotada)
    road_spacing_m: float = 260.0
    road_rotation_deg: float = 11.0
    mapper_speed_m_per_step: float = 52.0
    consumer_speed_m_per_step: float = 34.0
    mapper_start_radius_m: float = 260.0

    # Localización: exigir varias anclas para no fingir cobertura
    min_anchors_to_locate: int = 3
    min_location_confidence: float = 0.58
    max_location_accuracy_m: float = 180.0

    # Para UI: consumer localizado con mapa histórico y sin mapper cercano
    stored_map_mapper_distance_m: float = 420.0

    # Historial visual
    trail_points: int = 90

    # -----------------------------
    # Backend: confianza
    # -----------------------------
    min_mapper_observations_for_trust: int = 2

    weak_min_devices: int = 3
    weak_min_observations: int = 6
    weak_max_spread_m: float = 85.0
    weak_min_position_confidence: float = 0.72
    weak_max_position_accuracy_m: float = 70.0

    mobile_spread_threshold_m: float = 95.0
    mobile_min_observations: int = 6

    # -----------------------------
    # Consumer / offload
    # -----------------------------
    batch_size: int = 18

    # Cache de la última solución: si el fingerprint casi no cambió,
    # puede reutilizarse por pocos segundos sin nueva query.
    location_cache_ttl_s: float = 10.0
    location_cache_jaccard: float = 0.78

    # -----------------------------
    # Celdas
    # -----------------------------
    hex_radius_m: float = 180.0
    cell_min_trusted_aps: int = 3

    # -----------------------------
    # Frontend
    # -----------------------------
    max_ap_markers: int = 450
    websocket_push_s: float = 0.8

    seed: int = 44


CFG = Config()
