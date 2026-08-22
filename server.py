from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import uvicorn

from config import CFG
from simulation import Simulation


BASE_DIR = Path(__file__).resolve().parent
WEB_DIR = BASE_DIR / "web"

app = FastAPI(
    title="POC WiFi Location v4.1",
    description="20 mappers + 50 consumers + backend + hex coverage + OSM dashboard",
)

sim = Simulation()

app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.get("/")
def index():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/state")
def api_state():
    return sim.state()


@app.get("/api/config")
def api_config():
    return {
        "mappers": CFG.num_mappers,
        "consumers": CFG.num_consumers,
        "fixed_aps": CFG.num_fixed_aps,
        "mobile_aps": CFG.num_mobile_aps,
        "late_fixed_aps": CFG.late_fixed_aps,
        "hex_radius_m": CFG.hex_radius_m,
        "batch_size": CFG.batch_size,
        "road_source": sim.roads.source,
        "road_error": sim.roads.load_error,
        "osm_nodes": sim.roads.osm_node_count,
    }


@app.post("/api/control/{action}")
def api_control(action: str):
    action = action.lower()
    if action == "pause":
        sim.paused = True
    elif action == "resume":
        sim.paused = False
    elif action == "reset":
        sim.reset()
    else:
        return {"ok": False, "error": "action must be pause, resume or reset"}
    return {"ok": True, "action": action}


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    try:
        while True:
            await ws.send_json(sim.state())
            await asyncio.sleep(CFG.websocket_push_s)
    except WebSocketDisconnect:
        pass


@app.on_event("startup")
async def start_simulation():
    async def runner():
        while True:
            sim.step()
            await asyncio.sleep(CFG.wall_seconds_per_step)

    asyncio.create_task(runner())


if __name__ == "__main__":
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=8000,
        log_level="warning",
    )
