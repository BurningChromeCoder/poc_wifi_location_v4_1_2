from __future__ import annotations

import argparse
import json
import os
import ssl
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from config import CFG
from geo import xy_to_geo
from models import XY


BASE = Path(__file__).resolve().parent
OUT = BASE / "data" / "osm_roads.json"
STATUS = BASE / "data" / "osm_status.json"

ENDPOINTS = [
    "https://overpass.private.coffee/api/interpreter",
    "https://z.overpass-api.de/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]


def write_status(**kwargs):
    STATUS.parent.mkdir(parents=True, exist_ok=True)
    STATUS.write_text(
        json.dumps(kwargs, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def bbox():
    sw = xy_to_geo(
        XY(
            -CFG.width_m / 2 - 250,
            -CFG.height_m / 2 - 250,
        )
    )
    ne = xy_to_geo(
        XY(
            CFG.width_m / 2 + 250,
            CFG.height_m / 2 + 250,
        )
    )

    return (
        min(sw.lat, ne.lat),
        min(sw.lon, ne.lon),
        max(sw.lat, ne.lat),
        max(sw.lon, ne.lon),
    )


def build_query():
    south, west, north, east = bbox()

    return f"""
[out:json][timeout:30];
way
  ["highway"~"^(motorway|trunk|primary|secondary|tertiary|residential|unclassified|living_street|service)$"]
  ({south},{west},{north},{east});
(._;>;);
out body;
""".strip()


def validate_payload(payload):
    elements = payload.get("elements", [])

    ways = [
        e for e in elements
        if e.get("type") == "way"
        and e.get("nodes")
    ]
    nodes = [
        e for e in elements
        if e.get("type") == "node"
        and "lat" in e
        and "lon" in e
    ]

    if len(ways) < 20 or len(nodes) < 100:
        raise RuntimeError(
            f"respuesta insuficiente: ways={len(ways)}, nodes={len(nodes)}"
        )

    return len(ways), len(nodes)


def save_payload(payload, endpoint, transport):
    ways, nodes = validate_payload(payload)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
        ),
        encoding="utf-8",
    )

    write_status(
        ok=True,
        source="osm",
        endpoint=endpoint,
        transport=transport,
        ways=ways,
        nodes=nodes,
        cache=str(OUT),
        error=None,
    )

    print()
    print("OK: red vial real de OpenStreetMap descargada.")
    print(f"Endpoint:   {endpoint}")
    print(f"Transporte: {transport}")
    print(f"Ways:       {ways}")
    print(f"Nodes:      {nodes}")
    print(f"Cache:      {OUT}")

    return True


def request_python(endpoint, query, timeout):
    body = urllib.parse.urlencode({"data": query}).encode("utf-8")

    req = urllib.request.Request(
        endpoint,
        data=body,
        method="POST",
        headers={
            "User-Agent": "POC-WiFi-Location-v4.1.2/1.0",
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Referer": "http://127.0.0.1:8000/",
        },
    )

    with urllib.request.urlopen(req, timeout=timeout) as response:
        raw = response.read()

    return json.loads(raw.decode("utf-8"))


def have_windows_curl():
    try:
        result = subprocess.run(
            ["curl.exe", "--version"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return result.returncode == 0
    except Exception:
        return False


def request_windows_curl(endpoint, query, timeout):
    """
    Windows 10/11 incluye curl.exe normalmente compilado con Schannel.
    Eso permite usar el trust store de Windows cuando Python/OpenSSL tiene
    una cadena CA distinta o desactualizada.

    NO usa -k / --insecure.
    """
    with tempfile.TemporaryDirectory(prefix="wifi_poc_osm_") as tmp:
        tmp_path = Path(tmp)
        query_file = tmp_path / "query.txt"
        output_file = tmp_path / "response.json"

        query_file.write_text(query, encoding="utf-8")

        cmd = [
            "curl.exe",
            "--fail",
            "--silent",
            "--show-error",
            "--location",
            "--connect-timeout", "12",
            "--max-time", str(int(timeout)),
            "--retry", "1",
            "--retry-delay", "3",
            "-A", "POC-WiFi-Location-v4.1.2/1.0",
            "-H", "Accept: application/json",
            "--data-urlencode", f"data@{query_file}",
            "-o", str(output_file),
            endpoint,
        ]

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout + 10,
        )

        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip()
            raise RuntimeError(
                f"curl.exe rc={result.returncode}: {detail}"
            )

        if not output_file.exists() or output_file.stat().st_size < 100:
            raise RuntimeError("curl.exe no produjo una respuesta JSON válida")

        return json.loads(output_file.read_text(encoding="utf-8"))


def is_ssl_verify_error(exc):
    text = f"{type(exc).__name__}: {exc}".lower()
    return (
        "certificate_verify_failed" in text
        or "certificate has expired" in text
        or "ssl" in text and "certificate" in text
    )


def fetch(timeout=45):
    query = build_query()
    failures = []
    ssl_failures = 0
    curl_available = have_windows_curl()

    print(f"Python: {os.sys.version.split()[0]}")
    print(f"OpenSSL: {ssl.OPENSSL_VERSION}")
    print(f"curl.exe disponible: {'sí' if curl_available else 'no'}")
    print()

    for endpoint in ENDPOINTS:
        print(f"  Probando Python/OpenSSL: {endpoint}")

        try:
            payload = request_python(endpoint, query, timeout)
            return save_payload(
                payload,
                endpoint,
                "python-urllib/OpenSSL",
            )

        except Exception as exc:
            msg = f"{type(exc).__name__}: {exc}"
            print(f"    FALLÓ: {msg}")
            failures.append(
                f"python {endpoint} -> {msg}"
            )

            if is_ssl_verify_error(exc):
                ssl_failures += 1

                if curl_available:
                    print("    TLS de Python falló; probando curl.exe/Schannel...")

                    try:
                        payload = request_windows_curl(
                            endpoint,
                            query,
                            timeout,
                        )

                        return save_payload(
                            payload,
                            endpoint,
                            "curl.exe / Windows Schannel",
                        )

                    except Exception as curl_exc:
                        curl_msg = (
                            f"{type(curl_exc).__name__}: {curl_exc}"
                        )
                        print(f"    curl.exe FALLÓ: {curl_msg}")
                        failures.append(
                            f"curl {endpoint} -> {curl_msg}"
                        )

        # Evitar golpear instancias compartidas agresivamente.
        time.sleep(1.0)

    diagnostic = (
        " | ".join(failures)
        if failures
        else "fallo desconocido"
    )

    write_status(
        ok=False,
        source="synthetic",
        endpoint=None,
        transport=None,
        ways=0,
        nodes=0,
        cache=str(OUT),
        python_version=os.sys.version,
        openssl=ssl.OPENSSL_VERSION,
        ssl_failures=ssl_failures,
        curl_available=curl_available,
        error=diagnostic,
    )

    print()
    print("=" * 64)
    print("NO se pudo descargar la red vial OSM.")
    print("=" * 64)

    if ssl_failures >= 2:
        print()
        print(
            "Se detectaron fallos TLS/certificado en varios dominios "
            "independientes."
        )
        print(
            "Eso suele indicar un problema local: reloj de Windows, "
            "CA/trust store de Python, proxy o inspección HTTPS de antivirus."
        )

        if curl_available:
            print(
                "curl.exe/Schannel también fue probado sin desactivar "
                "la verificación TLS."
            )

        print()
        print("Pruebas recomendadas en CMD:")
        print("  curl.exe -Iv https://overpass.private.coffee/")
        print("  python -c \"import ssl; print(ssl.OPENSSL_VERSION)\"")
        print("  w32tm /query /status")
        print()
        print(
            "También abrir en Chrome/Edge:"
        )
        print("  https://overpass.private.coffee/")
        print()
        print(
            "Si el navegador también marca certificado vencido, revisar "
            "reloj, proxy/VPN o inspección HTTPS del antivirus."
        )

    print()
    print("El POC continuará con la red sintética.")
    print(f"Diagnóstico completo: {STATUS}")

    return False


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--if-missing",
        action="store_true",
        help="No vuelve a descargar si ya existe una cache válida.",
    )

    parser.add_argument(
        "--force",
        action="store_true",
        help="Fuerza una nueva descarga aunque exista cache.",
    )

    args = parser.parse_args()

    if (
        args.if_missing
        and not args.force
        and OUT.exists()
        and OUT.stat().st_size > 10_000
    ):
        try:
            payload = json.loads(
                OUT.read_text(encoding="utf-8")
            )
            ways, nodes = validate_payload(payload)

            write_status(
                ok=True,
                source="osm",
                endpoint="cache",
                transport="local-cache",
                ways=ways,
                nodes=nodes,
                cache=str(OUT),
                error=None,
            )

            print("OSM cache válida encontrada.")
            print(f"Cache: {OUT}")
            print(f"Ways: {ways} | Nodes: {nodes}")
            return 0

        except Exception as exc:
            print(
                f"Cache OSM inválida; se volverá a descargar: {exc}"
            )
            try:
                OUT.unlink()
            except OSError:
                pass

    # Siempre devolvemos 0 porque existe fallback sintético.
    fetch()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
