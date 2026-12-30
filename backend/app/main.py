import asyncio
from contextlib import asynccontextmanager
from threading import Event

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import auth, config, realtime
from .api import dashboard, integrations
from .db import migrate, pool
from .mqtt_bridge import MqttBridge

bridge = MqttBridge()


@asynccontextmanager
async def lifespan(app):
    if config.CAMERA_ENABLED:
        from .plate_onnx import load_models

        load_models()
    pool.open(wait=True)
    listener = None
    stop_listener = Event()
    try:
        migrate()
        auth.bootstrap_owner()
        bridge.start()
        listener = asyncio.create_task(asyncio.to_thread(realtime.listen, stop_listener, asyncio.get_running_loop()))
        yield
    finally:
        if listener:
            stop_listener.set()
            await listener
        bridge.stop()
        pool.close()


app = FastAPI(title='Smart Parking', lifespan=lifespan)
app.include_router(auth.router)
app.include_router(dashboard)
app.include_router(integrations)
app.include_router(realtime.router)


@app.get('/healthz')
def health():
    return {'ready': True, 'mqtt_connected': bool(bridge.client and bridge.client.is_connected())}


frontend_dist = config.ROOT / 'frontend' / 'dist'
if (frontend_dist / 'index.html').is_file():
    app.mount('/', StaticFiles(directory=frontend_dist, html=True), name='frontend')
