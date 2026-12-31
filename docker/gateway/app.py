"""
Drone-sim session gateway
=========================

One Docker container per user session. The gateway:
  * creates / resumes / deletes session containers (Docker Engine API)
  * reverse-proxies HTTP and WebSocket traffic to the caller's own container
  * enforces a per-session secret token and a global capacity limit
  * reaps idle sessions

All session state lives in Docker labels, so the gateway itself is stateless
and can be restarted (or replicated) without losing running sessions.

Routes (all under /api):
  POST   /api/sessions                          create or resume  {session_id?, token?}
  GET    /api/sessions/{sid}                    session state
  DELETE /api/sessions/{sid}                    stop + remove container
  GET    /api/capacity                          active / max sessions
  ANY    /api/s/{sid}/http/{path}               -> session:8000/{path}
  WS     /api/s/{sid}/ws/{service}/{path}       -> session:{api|telemetry|control}/{path}
Auth: header  X-Session-Token: <token>   or   ?token=<token>  (needed for WebSockets)
"""

import asyncio
import hashlib
import hmac
import logging
import os
import re
import secrets
import time
from contextlib import asynccontextmanager
from typing import Optional

import docker
import httpx
import websockets
from docker.errors import APIError, NotFound
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

log = logging.getLogger("gateway")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

# ----------------------------------------------------------------------------
# Config
# ----------------------------------------------------------------------------
SESSION_IMAGE = os.environ.get("SESSION_IMAGE", "dronesim-session:latest")
SESSION_NETWORK = os.environ.get("SESSION_NETWORK", "dronesim-net")
MAX_SESSIONS = int(os.environ.get("MAX_SESSIONS", "3"))
SESSION_CPUS = float(os.environ.get("SESSION_CPUS", "3"))
SESSION_MEMORY = os.environ.get("SESSION_MEMORY", "4g")
SESSION_SHM = os.environ.get("SESSION_SHM", "1g")
IDLE_TIMEOUT_S = int(os.environ.get("IDLE_TIMEOUT_S", "1800"))
READY_TIMEOUT_S = int(os.environ.get("READY_TIMEOUT_S", "90"))
GPU = os.environ.get("SESSION_GPU", "none")  # none | dri | nvidia
# Host group ids owning /dev/dri/* (video, render) – detected by scripts/platform.sh.
# The gateway runs in its own container and cannot see the host's /dev/dri itself.
DRI_GIDS = [g for g in os.environ.get("SESSION_DRI_GIDS", "").split(",") if g.strip()]
# Software GL (llvmpipe) spawns one thread per *host* core by default; under a
# cgroup CPU quota that throttles Gazebo to a fraction of real time.
LP_THREADS = os.environ.get("SESSION_LP_THREADS") or str(max(1, int(SESSION_CPUS) - 1))

LABEL = "dronesim.session"
NAME_PREFIX = "dronesim-sess-"
SERVICES = {"api": 8000, "telemetry": 9001, "control": 8765}
SID_RE = re.compile(r"^[a-z0-9]{8,32}$")

HOP_HEADERS = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te",
    "trailers", "transfer-encoding", "upgrade", "host", "content-length",
    "x-session-token",
}

dclient = docker.from_env()
http: Optional[httpx.AsyncClient] = None
last_activity: dict[str, float] = {}
open_sockets: dict[str, int] = {}
create_lock = asyncio.Lock()


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------
def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _host(sid: str) -> str:
    return f"{NAME_PREFIX}{sid}"


def _touch(sid: str) -> None:
    last_activity[sid] = time.time()


def _get_container(sid: str):
    try:
        return dclient.containers.get(_host(sid))
    except NotFound:
        return None


def _list_sessions():
    return dclient.containers.list(all=True, filters={"label": LABEL})


async def _authorize(sid: str, token: Optional[str]):
    if not SID_RE.match(sid or ""):
        raise HTTPException(400, "invalid session id")
    c = await run_in_threadpool(_get_container, sid)
    if c is None:
        raise HTTPException(404, "session not found")
    expected = c.labels.get("dronesim.token_sha256", "")
    if not token or not hmac.compare_digest(expected, _hash(token)):
        raise HTTPException(403, "invalid session token")
    return c


def _ensure_network():
    try:
        dclient.networks.get(SESSION_NETWORK)
    except NotFound:
        dclient.networks.create(SESSION_NETWORK, driver="bridge")


def _create_container(sid: str, token: str):
    kwargs = dict(
        image=SESSION_IMAGE,
        name=_host(sid),
        detach=True,
        network=SESSION_NETWORK,
        labels={
            LABEL: sid,
            "dronesim.token_sha256": _hash(token),
            "dronesim.created": str(int(time.time())),
        },
        environment={
            "SESSION_ID": sid,
            "GZ_PARTITION": f"sess_{sid}",
            # 0..101 are valid with default DDS port mapping; ROS_LOCALHOST_ONLY already isolates
            "ROS_DOMAIN_ID": str(int(sid[:6], 36) % 100 + 1),
            "CORS_ORIGINS": "*",
            "LP_NUM_THREADS": LP_THREADS,
        },
        nano_cpus=int(SESSION_CPUS * 1e9),
        mem_limit=SESSION_MEMORY,
        shm_size=SESSION_SHM,
        pids_limit=4096,
        restart_policy={"Name": "no"},
        security_opt=["no-new-privileges"],
        cap_drop=["ALL"],
    )
    if GPU == "dri":
        # Path is resolved by the Docker daemon on the host, not inside this container
        kwargs["devices"] = ["/dev/dri:/dev/dri"]
        if DRI_GIDS:
            kwargs["group_add"] = DRI_GIDS
    elif GPU == "nvidia":
        kwargs["device_requests"] = [docker.types.DeviceRequest(count=-1, capabilities=[["gpu"]])]
    return dclient.containers.run(**kwargs)


def _remove(sid: str):
    c = _get_container(sid)
    if c is not None:
        try:
            c.remove(force=True)
        except (NotFound, APIError) as e:
            log.warning("remove %s: %s", sid, e)
    last_activity.pop(sid, None)
    open_sockets.pop(sid, None)


async def _wait_ready(sid: str) -> bool:
    deadline = time.time() + READY_TIMEOUT_S
    while time.time() < deadline:
        try:
            r = await http.get(f"http://{_host(sid)}:8000/status", timeout=2)
            if r.status_code == 200:
                return True
        except httpx.HTTPError:
            pass
        await asyncio.sleep(1)
    return False


# ----------------------------------------------------------------------------
# Idle reaper
# ----------------------------------------------------------------------------
async def reaper():
    while True:
        await asyncio.sleep(60)
        try:
            now = time.time()
            for c in await run_in_threadpool(_list_sessions):
                sid = c.labels.get(LABEL)
                if c.status in ("exited", "dead"):
                    log.info("reaping dead session %s", sid)
                    await run_in_threadpool(_remove, sid)
                    continue
                if open_sockets.get(sid, 0) > 0:
                    continue
                seen = last_activity.setdefault(sid, now)  # unknown after gateway restart: grace period
                if now - seen > IDLE_TIMEOUT_S:
                    log.info("reaping idle session %s (idle %ds)", sid, now - seen)
                    await run_in_threadpool(_remove, sid)
        except Exception:
            log.exception("reaper error")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global http
    http = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=5.0))
    await run_in_threadpool(_ensure_network)
    task = asyncio.create_task(reaper())
    yield
    task.cancel()
    await http.aclose()


app = FastAPI(title="Drone-sim session gateway", lifespan=lifespan)


# ----------------------------------------------------------------------------
# Session lifecycle
# ----------------------------------------------------------------------------
class SessionRequest(BaseModel):
    session_id: Optional[str] = None
    token: Optional[str] = None


@app.get("/api/healthz")
async def healthz():
    return {"ok": True}


@app.get("/api/capacity")
async def capacity():
    running = [c for c in await run_in_threadpool(_list_sessions) if c.status == "running"]
    return {"active": len(running), "max": MAX_SESSIONS}


@app.post("/api/sessions")
async def create_or_resume(req: SessionRequest):
    # Resume an existing session if the caller still owns it
    if req.session_id and req.token and SID_RE.match(req.session_id):
        c = await run_in_threadpool(_get_container, req.session_id)
        if c is not None and hmac.compare_digest(
            c.labels.get("dronesim.token_sha256", ""), _hash(req.token)
        ):
            if c.status != "running":
                await run_in_threadpool(c.start)
            if not await _wait_ready(req.session_id):
                raise HTTPException(504, "session did not become ready")
            _touch(req.session_id)
            return {"session_id": req.session_id, "token": req.token, "resumed": True}

    async with create_lock:
        running = [c for c in await run_in_threadpool(_list_sessions) if c.status == "running"]
        if len(running) >= MAX_SESSIONS:
            raise HTTPException(503, f"all {MAX_SESSIONS} simulation slots are busy, try again later")
        sid = secrets.token_hex(6)
        token = secrets.token_urlsafe(32)
        try:
            await run_in_threadpool(_create_container, sid, token)
        except docker.errors.ImageNotFound:
            raise HTTPException(500, f"session image {SESSION_IMAGE} not built")
    log.info("created session %s", sid)
    _touch(sid)
    if not await _wait_ready(sid):
        await run_in_threadpool(_remove, sid)
        raise HTTPException(504, "session did not become ready")
    return {"session_id": sid, "token": token, "resumed": False}


@app.get("/api/sessions/{sid}")
async def session_state(sid: str, request: Request):
    c = await _authorize(sid, request.headers.get("x-session-token") or request.query_params.get("token"))
    _touch(sid)
    return {"session_id": sid, "container": c.status, "health": c.attrs.get("State", {}).get("Health", {}).get("Status")}


@app.delete("/api/sessions/{sid}")
async def delete_session(sid: str, request: Request):
    await _authorize(sid, request.headers.get("x-session-token") or request.query_params.get("token"))
    await run_in_threadpool(_remove, sid)
    log.info("deleted session %s", sid)
    return {"deleted": sid}


# ----------------------------------------------------------------------------
# HTTP proxy
# ----------------------------------------------------------------------------
@app.api_route("/api/s/{sid}/http/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def proxy_http(sid: str, path: str, request: Request):
    await _authorize(sid, request.headers.get("x-session-token") or request.query_params.get("token"))
    _touch(sid)
    params = [(k, v) for k, v in request.query_params.multi_items() if k != "token"]
    headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP_HEADERS}
    try:
        upstream = await http.request(
            request.method,
            f"http://{_host(sid)}:8000/{path}",
            params=params,
            headers=headers,
            content=await request.body(),
        )
    except httpx.HTTPError as e:
        raise HTTPException(502, f"session unreachable: {e}")
    out_headers = {k: v for k, v in upstream.headers.items() if k.lower() not in HOP_HEADERS | {"content-encoding"}}
    return Response(upstream.content, status_code=upstream.status_code, headers=out_headers)


# ----------------------------------------------------------------------------
# WebSocket proxy
# ----------------------------------------------------------------------------
@app.websocket("/api/s/{sid}/ws/{service}/{path:path}")
async def proxy_ws(websocket: WebSocket, sid: str, service: str, path: str):
    try:
        await _authorize(sid, websocket.query_params.get("token"))
    except HTTPException as e:
        await websocket.close(code=4403 if e.status_code == 403 else 4404)
        return
    port = SERVICES.get(service)
    if port is None:
        await websocket.close(code=4400)
        return

    await websocket.accept()
    open_sockets[sid] = open_sockets.get(sid, 0) + 1
    _touch(sid)
    target = f"ws://{_host(sid)}:{port}/{path}"
    try:
        async with websockets.connect(target, max_size=None, open_timeout=10) as upstream:

            async def client_to_upstream():
                while True:
                    msg = await websocket.receive()
                    if msg["type"] == "websocket.disconnect":
                        break
                    _touch(sid)
                    if msg.get("text") is not None:
                        await upstream.send(msg["text"])
                    elif msg.get("bytes") is not None:
                        await upstream.send(msg["bytes"])

            async def upstream_to_client():
                async for data in upstream:
                    if isinstance(data, bytes):
                        await websocket.send_bytes(data)
                    else:
                        await websocket.send_text(data)

            tasks = [asyncio.create_task(client_to_upstream()), asyncio.create_task(upstream_to_client())]
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in pending:
                t.cancel()
    except (OSError, websockets.exceptions.WebSocketException, WebSocketDisconnect) as e:
        log.info("ws %s/%s closed: %s", sid, service, e)
    finally:
        open_sockets[sid] = max(0, open_sockets.get(sid, 1) - 1)
        _touch(sid)
        try:
            await websocket.close()
        except Exception:
            pass
