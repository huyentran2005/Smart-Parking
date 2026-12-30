import asyncio
import logging
from contextlib import suppress
from time import time

import psycopg
from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder

from . import config
from .api import parking_state
from .auth import authenticate

log = logging.getLogger(__name__)
router = APIRouter()
topics = {'parking', 'sessions', 'captures', 'cards'}
subscribers: dict[asyncio.Event, set[str]] = {}
listening = False


def broadcast(topic):
    for wake, pending in subscribers.items():
        pending.add(topic)
        wake.set()


def set_listening(online):
    global listening
    listening = online
    broadcast('sync' if online else 'offline')


def listen(stop, loop):
    while not stop.is_set():
        try:
            with psycopg.connect(config.DATABASE_URL, autocommit=True, connect_timeout=5) as conn:
                conn.execute('LISTEN parking_dashboard')
                loop.call_soon_threadsafe(set_listening, True)
                while not stop.is_set():
                    for notice in conn.notifies(timeout=1):
                        if notice.payload in topics:
                            loop.call_soon_threadsafe(broadcast, notice.payload)
        except psycopg.Error:
            log.exception('Dashboard notification connection failed')
        finally:
            loop.call_soon_threadsafe(set_listening, False)
        stop.wait(2)


@router.websocket('/api/v1/live')
async def live(websocket: WebSocket):
    await websocket.accept()
    try:
        authorization = await asyncio.wait_for(websocket.receive_text(), timeout=5)
        account = await run_in_threadpool(authenticate, authorization)
    except (HTTPException, TimeoutError, KeyError):
        await websocket.close(code=1008)
        return
    except WebSocketDisconnect:
        return

    wake = asyncio.Event()
    pending: set[str] = set()
    subscribers[wake] = pending
    receiver = asyncio.create_task(websocket.receive())
    try:
        await websocket.send_json({'type': 'sync' if listening else 'offline'})
        while True:
            remaining = account['exp'] - time()
            if remaining <= 0:
                await websocket.close(code=1008)
                return
            waiter = asyncio.create_task(wake.wait())
            try:
                done, _ = await asyncio.wait((receiver, waiter), timeout=min(20, remaining),
                                             return_when=asyncio.FIRST_COMPLETED)
            finally:
                waiter.cancel()
                with suppress(asyncio.CancelledError):
                    await waiter
            if receiver.done():
                if receiver.result()['type'] != 'websocket.disconnect':
                    await websocket.close(code=1008)
                return
            if time() >= account['exp']:
                await websocket.close(code=1008)
                return
            if not done and not wake.is_set():
                await websocket.send_json({'type': 'heartbeat'})
                continue
            wake.clear()
            changed = sorted(pending)
            pending.clear()
            if 'sync' in changed or 'offline' in changed:
                await websocket.send_json({'type': 'sync' if listening else 'offline'})
                continue
            message = {'type': 'change', 'topics': changed}
            if 'parking' in changed:
                message['parking'] = await run_in_threadpool(parking_state)
            await websocket.send_json(jsonable_encoder(message))
    except WebSocketDisconnect:
        pass
    except psycopg.Error:
        log.exception('Could not load live parking state')
        await websocket.close(code=1011)
    finally:
        del subscribers[wake]
        receiver.cancel()
        with suppress(asyncio.CancelledError):
            await receiver
