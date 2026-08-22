# POC WiFi Location v4

Simulador visual de arquitectura para geolocalización WiFi con backend central, 20 nodos Mapper con GPS, 50 Consumers sin GPS, aprendizaje incremental y celdas geográficas dibujadas sobre OpenStreetMap.

## Objetivo

Validar visualmente y de forma reproducible esta arquitectura:

```text
20 x ESP32 MAPPER + GPS
       │
       │ BSSID + RSSI + GPS + timestamp
       ▼
┌─────────────────────────────────────────────┐
│                   BACKEND                   │
│                                             │
│  AP database                               │
│  strong labels (GPS)                       │
│  weak labels (consumer inferido)           │
│  mobile AP detection                       │
│  positioning engine                        │
│  cache metrics                             │
│  hex-cell coverage                         │
└───────────────────┬─────────────────────────┘
                    │
                    │ BSSID + RSSI batch
                    ▼
          50 x ESP32 CONSUMER
                 SIN GPS

                    +
                    ▼
            WEB DASHBOARD
         Leaflet + OpenStreetMap
```

No es un mock estático: el backend realmente recibe observaciones simuladas, construye su base, responde localizaciones y se retroalimenta con weak labels.

---

# Qué es realista y qué es simulado

## Arquitectura realista

El POC implementa de forma representativa:

- 20 mappers independientes;
- 50 consumers independientes;
- BSSID como identificador principal;
- SSID como metadata;
- timestamps;
- batches;
- offload de posicionamiento al backend;
- cache breve en consumers;
- base central de AP;
- estados `candidate`, `trusted`, `mobile`;
- aprendizaje fuerte desde GPS;
- weak learning desde consumers;
- requisito de múltiples consumidores para promover un AP;
- descarte básico de AP móviles;
- métricas de tráfico;
- métricas de queries;
- celdas de cobertura;
- API HTTP;
- WebSocket;
- dashboard web.

## Simulado

Todavía son sintéticos:

- AP reales del entorno;
- RSSI;
- movimiento;
- GPS;
- interferencia;
- posición real de cada consumer.

La posición real de un Consumer **jamás se entrega al algoritmo de localización**.

Sólo se conserva dentro del simulador para:

1. generar qué redes puede "ver";
2. calcular el error real del experimento;
3. mostrar ground truth al activar Debug.

---

# Por qué esto no es una fantasía

Una simulación sería engañosa si hiciera:

```text
consumer.real_position
        ↓
backend
        ↓
"posición inferida"
```

V4 no hace eso.

El consumer sólo entrega:

```text
BSSID
RSSI
timestamp
```

El backend obtiene posición únicamente a partir de AP previamente aprendidos.

La posición real permanece aislada en la capa `radio/simulator.py` y en las métricas de evaluación.

---

# Estructura

```text
poc_wifi_location_v4/
│
├── config.py
├── models.py
├── geo.py
├── simulation.py
├── server.py
├── requirements.txt
├── start.bat
│
├── backend/
│   ├── __init__.py
│   ├── core.py
│   └── cells.py
│
├── devices/
│   ├── __init__.py
│   ├── mapper.py
│   └── consumer.py
│
├── radio/
│   ├── __init__.py
│   └── simulator.py
│
└── web/
    ├── index.html
    ├── app.js
    └── style.css
```

---

# Ejecución rápida en Windows

Requiere Python 3.10+.

Opción 1:

```text
doble click:
start.bat
```

El `.bat` instala FastAPI/Uvicorn y arranca el servidor.

Después abrir:

```text
http://127.0.0.1:8000
```

Opción 2 manual:

```bash
cd poc_wifi_location_v4
python -m pip install -r requirements.txt
python server.py
```

---

# OpenStreetMap

El frontend usa:

- Leaflet 1.9.4 desde CDN;
- tiles públicos de OpenStreetMap.

Por eso el navegador necesita acceso a Internet para ver el mapa base.

Si no hay Internet:

- el backend sigue funcionando;
- la simulación sigue funcionando;
- las capas podrían seguir renderizándose;
- no se descargarán los tiles de OSM.

Para producción no debería abusarse del servidor público de tiles de OSM. Este uso es únicamente POC/desarrollo.

---

# Coordenadas

El mundo sintético está centrado aproximadamente en:

```text
-34.6037, -58.3816
```

CABA.

Internamente la física usa metros `x/y`.

La capa `geo.py` convierte:

```text
x/y local
↕
lat/lon
```

mediante una aproximación equirectangular, adecuada para un área pequeña de unos pocos kilómetros.

---

# Mappers

`devices/mapper.py`

Cada Mapper representa un ESP32 con GPS.

En cada ciclo:

```text
mover
↓
GPS con pequeño error
↓
scan WiFi
↓
BSSID/RSSI
↓
backend.ingest_mapper()
```

Los mappers son la fuente de **strong labels**.

El backend nunca asume que el GPS es matemáticamente perfecto: se guarda una accuracy simulada.

---

# Consumers

`devices/consumer.py`

Cada Consumer representa un ESP32 sin GPS.

Hace:

```text
mover
↓
scan WiFi
↓
fingerprint BSSID
↓
¿cache reutilizable?
   ├─ sí → usar última solución unos segundos
   └─ no → query backend
             ↓
           posición
```

El backend recibe como máximo los AP más fuertes definidos por:

```python
batch_size = 18
```

---

# Cache del Consumer

La v4 añade una optimización importante.

Si dos scans consecutivos tienen fingerprints prácticamente iguales:

```text
scan 1:
A B C D E F

scan 2:
A B C D E F G
```

y todavía no venció:

```python
location_cache_ttl_s
```

el Consumer puede reutilizar durante pocos segundos la última localización.

Se compara la similitud mediante Jaccard.

Esto evita consultas redundantes.

La UI muestra:

```text
Cache hit
Backend queries
```

---

# Backend

`backend/core.py`

Cada BSSID mantiene:

```text
BSSID
SSID
status
position
confidence
last_seen
strong_observations
weak_observations
independent_devices
recent_positions
```

Estados:

```text
candidate
trusted
mobile
```

---

# Strong learning

Una observación de Mapper se registra como:

```text
source_kind = gps
```

Con suficientes observaciones:

```text
candidate
    ↓
trusted
```

Esas referencias pueden participar en localización.

---

# Weak learning

Este es el comportamiento clave de v3/v4.

Un Consumer observa:

```text
A known
B known
C unknown
D unknown
```

El backend calcula una posición usando A+B.

Si esa posición tiene:

- confidence suficiente;
- accuracy estimada aceptable;

entonces C y D pueden registrarse como:

```text
source_kind = inferred
```

Pero NO son GPS.

Para promover un BSSID débil a trusted se exige:

```text
N observaciones
+
N consumers independientes
+
baja dispersión espacial
```

Esto intenta impedir auto-confirmación circular.

---

# AP nuevos durante la simulación

Al llegar a:

```python
late_ap_step = 80
```

el simulador agrega:

```python
late_fixed_aps = 80
late_mapper_grace_steps = 55
```

AP que no existían cuando comenzó el mapeo.

Durante una breve ventana (`late_mapper_grace_steps`) esos AP representan zonas todavía no revisitadas por los mappers GPS. Los Consumers sí pueden observarlos. Esto permite demostrar de forma intencional el camino `unknown → candidate → weak → trusted`; después de esa ventana los mappers también pueden verlos y aportar ground truth fuerte.

Esto permite observar:

```text
unknown
↓
candidate
↓
weak observations
↓
trusted
```

en tiempo de ejecución.

El evento aparece en el panel lateral.

---

# AP móviles

La simulación contiene 60 hotspots móviles.

Se desplazan con el tiempo.

Un detalle importante: **no es correcto decidir que un AP es móvil sólo porque fue observado desde posiciones distantes**. Un AP fijo de largo alcance también puede verse desde muchos lugares.

Por eso V4 usa para la detección de movilidad únicamente observaciones **GPS del Mapper** con **RSSI fuerte** (`>= -68 dBm`). Los weak labels de Consumers no participan en esta clasificación, porque podrían introducir circularidad. Si esas observaciones GPS "cercanas" aparecen en zonas incompatibles entre sí, el BSSID pasa a:

```text
candidate/trusted
       ↓
     mobile
```

El estado `mobile` es conservador y queda fuera del motor de posicionamiento. La capa AP puede mostrar esos registros en rojo.

---

# Posicionamiento

V4 usa deliberadamente un algoritmo simple:

```text
trusted AP position
×
RSSI weight
×
AP confidence
↓
weighted centroid
```

Además genera:

```text
confidence
accuracy_m estimada
```

No pretende ser el mejor algoritmo de indoor/outdoor WiFi positioning.

La arquitectura está preparada para sustituirlo por:

- fingerprinting;
- weighted k-NN;
- particle filter;
- Kalman;
- Random Forest;
- XGBoost;
- red neuronal;
- fusión WiFi/GPS/IMU.

---

# Celdas hexagonales

`backend/cells.py`

Las celdas son una capa de observabilidad geográfica.

No se usan para "inventar" posiciones.

Cada hexágono agrega:

```text
trusted AP
candidate AP
mobile AP
mappers presentes
consumers presentes
coverage
confidence
```

Una celda bien mapeada aparece más favorable que una celda con poco conocimiento.

Esto responde visualmente:

> ¿Dónde tiene el backend suficientes referencias como para intentar localizar Consumers sin GPS?

---

# Por qué no usa H3 todavía

Para reducir dependencias, V4 implementa una grilla hexagonal métrica propia.

Tiene una ventaja para el POC:

```text
180 m realmente significa ~180 m
```

y el funcionamiento es visible en `geo.py`.

En producción puede reemplazarse por:

- H3;
- S2;
- geohash;
- PostGIS grid.

La lógica de negocio no depende de la implementación concreta de la celda.

---

# Dashboard

El dashboard permite activar/desactivar:

```text
Celdas
Mappers
Consumers
AP backend
Debug ground truth
```

## Mappers

Verdes.

Su posición corresponde al GPS simulado.

## Consumers

Azules.

La posición mostrada normalmente es la **posición calculada por el backend**.

## Ground truth

Rojo.

Sólo aparece si se activa:

```text
Debug: posición real consumers
```

Se dibuja una línea entre:

```text
posición inferida
↔
posición real
```

Esto permite ver visualmente el error sin contaminar el algoritmo.

---

# Métricas

El panel muestra:

```text
consumers localizados
AP trusted
AP candidate
AP mobile
weak → trusted
P50 error
P90 error
cache hit
tráfico
celdas cubiertas
backend queries
```

Estas métricas son más importantes que una única "accuracy promedio".

---

# Error P50 / P90

P50:

```text
50% de las localizaciones tienen error <= P50
```

P90:

```text
90% tienen error <= P90
```

P90 es especialmente útil porque expone los casos malos.

---

# Tráfico

La métrica de tráfico es una aproximación del payload lógico.

No incluye exactamente:

- TCP;
- TLS;
- headers HTTP completos;
- WebSocket;
- retransmisiones.

Sirve para comparar configuraciones del POC.

Para medición real se deberá capturar tráfico del ESP32 o backend.

---

# API

## Estado completo

```http
GET /api/state
```

## Configuración resumida

```http
GET /api/config
```

## Pausar

```http
POST /api/control/pause
```

## Reanudar

```http
POST /api/control/resume
```

## Reset

```http
POST /api/control/reset
```

## Streaming

```text
WS /ws
```

El dashboard usa WebSocket.

---

# Escala

Por defecto:

```text
20 mappers
50 consumers
900 AP fijos
60 AP móviles
80 AP tardíos
```

Total eventual:

```text
1.040 AP simulados
70 dispositivos
```

El RadioEnvironment utiliza **spatial hashing**, por lo que cada scan no necesita comparar contra todos los AP.

Sin ese índice:

```text
70 × ~1.000
```

comparaciones por ciclo.

Con buckets se inspecciona solamente la vecindad relevante.

---

# Parámetros importantes

`config.py`

### Cantidad de dispositivos

```python
num_mappers = 20
num_consumers = 50
```

### AP

```python
num_fixed_aps = 900
num_mobile_aps = 60
late_fixed_aps = 80
late_mapper_grace_steps = 55
```

### Alcance

```python
wifi_range_m = 190
```

### Batch

```python
batch_size = 18
```

### Cache

```python
location_cache_ttl_s = 10
location_cache_jaccard = 0.78
```

### Weak learning

```python
weak_min_devices = 3
weak_min_observations = 6
weak_max_spread_m = 85
```

### Mobile detection

```python
mobile_spread_threshold_m = 95
mobile_min_observations = 6
```

### Celdas

```python
hex_radius_m = 180
```

---

# Qué mirar durante la demo

## Primeros segundos

El backend sabe poco.

Esperable:

```text
trusted bajo
consumers sin localizar
coverage baja
```

## Después

Los mappers recorren el área.

Esperable:

```text
trusted ↑
consumers localizados ↑
celdas cubiertas ↑
P50/P90 empiezan a estabilizar
```

## Paso 80

Aparecen 80 AP nuevos.

Esperable:

```text
candidate ↑
weak labels ↑
```

## Más adelante

Si consumers independientes observan esos AP desde posiciones inferidas suficientemente buenas:

```text
weak → trusted
```

---

# Cómo convertir V4 en hardware real

La parte importante es que la UI/backend no tiene que cambiar radicalmente.

## Mapper real

Reemplazar:

```python
radio.scan()
radio.noisy_gps()
```

por firmware:

```text
WiFi.scanNetworks()
GPS UART/NMEA
HTTP/MQTT
```

Payload:

```json
{
  "device_id": "mapper-01",
  "timestamp": 1787420420,
  "gps": {
    "lat": -34.6037,
    "lon": -58.3816,
    "accuracy_m": 6
  },
  "aps": [
    {
      "bssid": "84:A4:23:10:22:31",
      "rssi": -46
    }
  ]
}
```

## Consumer real

```json
{
  "device_id": "consumer-14",
  "timestamp": 1787420425,
  "aps": [
    {
      "bssid": "84:A4:23:10:22:31",
      "rssi": -49
    },
    {
      "bssid": "CC:32:E5:91:01:A0",
      "rssi": -61
    }
  ]
}
```

Respuesta esperable:

```json
{
  "position": {
    "lat": -34.60372,
    "lon": -58.38152
  },
  "confidence": 0.88,
  "accuracy_m": 31,
  "matched": 7
}
```

---

# Qué faltaría para V5 / prueba de campo

1. Endpoints HTTP reales Mapper/Consumer.
2. SQLite/PostgreSQL.
3. PostGIS o H3.
4. Autenticación por dispositivo.
5. Replay protection.
6. Protección contra poisoning.
7. Aging de observaciones.
8. Fingerprinting k-NN.
9. Persistencia entre reinicios.
10. Ingesta MQTT.
11. Firmware ESP32 Mapper.
12. Firmware ESP32 Consumer.
13. Captura real de RSSI.
14. GPS real para ground truth.
15. Dataset de recorrido.
16. Comparativa P50/P90 por zona.
17. Pruebas de AP mesh/repetidores.
18. BLE como segunda radio.
19. IMU/odometría para vehículos.
20. Backend LLM sólo como supervisor/diagnóstico, no como motor de lat/lon.

---

# Interpretación correcta del POC

Si V4 funciona bien, demuestra:

- que la separación Mapper / Backend / Consumer es viable;
- que el Consumer puede ser liviano;
- que el mapa puede residir sólo en backend;
- que puede existir aprendizaje débil;
- que se puede visualizar coverage por zona;
- que 20+50 nodos son manejables en la arquitectura;
- que el sistema puede instrumentarse.

No demuestra todavía:

- precisión real en CABA;
- alcance real de ESP32;
- comportamiento RF entre edificios;
- precisión indoor;
- cobertura real de AP;
- consumo de batería;
- rendimiento de TLS en firmware;
- fiabilidad celular.

Esas respuestas requieren hardware y datos reales.

---

# Conclusión

V4 es deliberadamente un **simulador de arquitectura**, no una demo que pretende haber medido RF real.

El principio central sigue siendo:

```text
Mapper GPS
   ↓
siembra conocimiento

Consumer sin GPS
   ↓
consulta conocimiento

Backend
   ↓
localiza + aprende + mide cobertura
```

Las celdas permiten ver en el mapa dónde ese conocimiento es suficiente y dónde todavía no lo es.


---

# Calles reales de OpenStreetMap

V4.1 incorpora `fetch_osm_roads.py`.

Al ejecutar `start.bat`:

```text
1. instala/verifica dependencias
2. intenta descargar red vial OSM con Overpass
3. guarda cache en data/osm_roads.json
4. inicia servidor
5. abre http://127.0.0.1:8000
```

El downloader consulta sólo vías de circulación relevantes dentro del área simulada:

```text
motorway
trunk
primary
secondary
tertiary
residential
unclassified
living_street
service
```

Si la descarga funciona:

```text
road_source = osm
```

y los Mappers/Consumers se desplazan entre nodos de calles reales de OpenStreetMap.

Si no hay Internet, Overpass está saturado o la descarga falla:

```text
road_source = synthetic
```

y el sistema utiliza automáticamente la cuadrícula urbana rotada local.

El dashboard muestra:

```text
Calles: OSM reales
```

o:

```text
Calles: fallback
```

Esto evita que una falla externa deje inutilizable la demo.

La red OSM se cachea; no se vuelve a descargar en cada ejecución mientras exista `data/osm_roads.json`.



---

# Troubleshooting: `Calles: fallback`

Si el dashboard muestra:

```text
Calles: fallback
```

no significa que Leaflet/OpenStreetMap esté fallando. El mapa base puede verse perfectamente mientras la **red de movimiento** sigue siendo sintética.

Para que aparezca:

```text
Calles: OSM (...)
```

debe existir una cache válida:

```text
data/osm_roads.json
```

## Diagnóstico rápido

Ejecutar desde la carpeta del POC:

```bat
python fetch_osm_roads.py --force
```

V4.1.1 prueba varias instancias Overpass, no una sola:

```text
overpass.private.coffee
z.overpass-api.de
overpass-api.de
maps.mail.ru
```

Si una responde correctamente se verá:

```text
OK: red vial real de OpenStreetMap descargada.
Ways: ...
Nodes: ...
Cache: ...\data\osm_roads.json
```

Después reiniciar `server.py`.

Si todas fallan, el script deja el detalle en:

```text
data/osm_status.json
```

Ejemplos de causas:

```text
HTTP 429
timeout
DNS
SSL/certificado
firewall/proxy
respuesta Overpass incompleta
```

El dashboard también muestra el motivo de fallback en `Eventos backend`.

## Diferencia importante

```text
Leaflet + tiles OSM
```

es solamente la imagen del mapa.

```text
osm_roads.json
```

es el grafo de calles que usa la simulación para mover los 70 dispositivos.

Por eso puede verse el mapa de OpenStreetMap pero seguir apareciendo:

```text
Calles: fallback
```



---

# V4.1.2: fallback TLS específico para Windows

Si Python muestra:

```text
[SSL: CERTIFICATE_VERIFY_FAILED] certificate has expired
```

en varios endpoints distintos, `fetch_osm_roads.py` prueba automáticamente:

```text
Python urllib / OpenSSL
        ↓ si falla certificado
curl.exe / Windows Schannel
```

`curl.exe` viene incluido normalmente con Windows 10/11 y, en las builds estándar de Windows, utiliza la infraestructura TLS/certificados del sistema.

**No se utiliza `-k` ni `--insecure`.** La validación del certificado permanece habilitada.

Esto permite distinguir dos casos:

## Caso A

```text
Python/OpenSSL → FAIL
curl.exe/Schannel → OK
```

Problema muy probablemente limitado al trust store/cadena TLS de Python.

El POC sigue usando OSM normalmente.

## Caso B

```text
Python/OpenSSL → FAIL
curl.exe/Schannel → FAIL
```

El problema está probablemente fuera del script:

```text
fecha/hora incorrecta
proxy HTTPS
VPN
inspección TLS de antivirus
certificado raíz/intermedio local
firewall corporativo
```

Pruebas:

```bat
curl.exe -Iv https://overpass.private.coffee/
python -c "import ssl; print(ssl.OPENSSL_VERSION)"
w32tm /query /status
```

Y abrir en Chrome/Edge:

```text
https://overpass.private.coffee/
```

El diagnóstico completo queda en:

```text
data\osm_status.json
```

