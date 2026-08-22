@echo off
cd /d "%~dp0"

echo ============================================================
echo POC WiFi Location v4.1.2
echo ============================================================
echo.

echo [1/3] Instalando/verificando dependencias...
python -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo ERROR instalando dependencias.
    pause
    exit /b 1
)

echo.
echo [2/3] Cargando red vial real de OpenStreetMap...
python fetch_osm_roads.py --if-missing

echo.
if exist "data\osm_roads.json" (
    echo OSM cache encontrada. El servidor intentara usar calles reales.
) else (
    echo AVISO: no existe data\osm_roads.json.
    echo El dashboard mostrara FALLBACK.
    echo Para reintentar manualmente:
    echo     python fetch_osm_roads.py --force
)

echo.
echo [3/3] Iniciando servidor...
start "POC WiFi Location v4.1.2 Server" cmd /k "python server.py"

timeout /t 2 /nobreak >nul
start "" "http://127.0.0.1:8000"

echo.
echo Dashboard abierto:
echo http://127.0.0.1:8000
echo.
echo Si Calles muestra FALLBACK, revisar:
echo     data\osm_status.json
echo o ejecutar:
echo     python fetch_osm_roads.py --force
echo.
timeout /t 5 /nobreak >nul
