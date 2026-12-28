#!/usr/bin/env python3
"""
Robust mavsdk_keyboard_server.py

- Connects to PX4 via MAVSDK (uses udpout://127.0.0.1:14550 so PX4 Normal->remote port 14550 receives it)
- Starts an offboard loop that periodically sends the latest VelocityBodyYawspeed
- Exposes a WebSocket server on 0.0.0.0:8765 that accepts JSON messages to set velocities
- Logs plenty of info to diagnose issues (no silent crashes)
"""

import asyncio
import json
import logging
import signal
import traceback

from mavsdk import System
from mavsdk.offboard import VelocityBodyYawspeed, OffboardError
import websockets

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("mavsdk_keyboard_server")

WS_LISTEN_HOST = "0.0.0.0"
WS_LISTEN_PORT = 8765
# Use udpout -> send to PX4 Normal remote port 14550
# (PX4 printed "remote port 14550" earlier)
MAVSDK_ADDRESS = "udp://:14541"

# Shared state
latest_cmd = {"vx": 0.0, "vy": 0.0, "vz": 0.0, "yaw": 0.0}
cmd_lock = asyncio.Lock()
clients = set()

async def mavsdk_connect():
    drone = System()
    log.info(f"Connecting MAVSDK -> {MAVSDK_ADDRESS}")
    await drone.connect(system_address=MAVSDK_ADDRESS)
    log.info("Waiting for MAVSDK system discovery...")
    # Wait for a connection state that is connected
    async for state in drone.core.connection_state():
        if state.is_connected:
            log.info("MAVSDK: connected to vehicle")
            break
        await asyncio.sleep(0.1)
    return drone

async def offboard_loop(drone: System, stop_event: asyncio.Event):
    SEND_HZ = 20.0
    period = 1.0 / SEND_HZ

    # Prime offboard once (send zero) then try to start offboard
    try:
        await drone.offboard.set_velocity_body(VelocityBodyYawspeed(0.0, 0.0, 0.0, 0.0))
        # await drone.offboard.start()
        log.info("Offboard loop running (waiting for arm/takeoff)")
    except OffboardError as e:
        log.exception(f"Offboard start failed: {e}")
        # Keep trying to send even if start failed so we can see logs
    except Exception:
        log.exception("Unexpected error while starting offboard:")

    while not stop_event.is_set():
        try:
            async with cmd_lock:
                c = latest_cmd.copy()
            # Log what we are about to send
            log.debug(f"Sending setpoint: vx={c['vx']} vy={c['vy']} vz={c['vz']} yaw={c['yaw']}")
            # Attempt to send; if offboard wasn't started this may raise; catch to log
            try:
                await drone.offboard.set_velocity_body(
                    VelocityBodyYawspeed(float(c["vx"]), float(c["vy"]), float(c["vz"]), float(c["yaw"]))
                )
            except Exception as e:
                log.debug(f"set_velocity_body error (continuing): {e}")
        except Exception:
            log.exception("Error in offboard loop")
        await asyncio.sleep(period)

    # Cleanup: try to stop offboard gracefully
    try:
        await drone.offboard.set_velocity_body(VelocityBodyYawspeed(0.0, 0.0, 0.0, 0.0))
        await asyncio.sleep(0.05)
        await drone.offboard.stop()
        log.info("Offboard stopped gracefully")
    except Exception:
        log.debug("Offboard stop raised (ignored)")

async def arm_and_takeoff(drone: System, alt: float, ws=None):
    try:
        log.info("Arm + takeoff requested")

        # 1️⃣ Arm
        await drone.action.arm()
        await asyncio.sleep(1)

        # 2️⃣ Takeoff normally (AUTO mode)
        await drone.action.set_takeoff_altitude(alt)
        await drone.action.takeoff()

        # 3️⃣ Wait until altitude reached
        async for pv in drone.telemetry.position_velocity_ned():
            z = -pv.position.down_m
            if z >= alt - 0.2:
                break
            await asyncio.sleep(0.2)

        log.info("Takeoff complete. Switching to OFFBOARD...")

        # 4️⃣ Send one velocity setpoint FIRST
        await drone.offboard.set_velocity_body(
            VelocityBodyYawspeed(0.0, 0.0, 0.0, 0.0)
        )

        # 5️⃣ Start Offboard AFTER takeoff
        await drone.offboard.start()

        log.info("✓ OFFBOARD MODE ACTIVE")

        if ws:
            await ws.send(json.dumps({
                "status": "armed_takeoff_complete",
                "alt": alt
            }))

    except Exception:
        log.exception("arm_and_takeoff failed")
        if ws:
            await ws.send(json.dumps({"status": "arm_takeoff_failed"}))

async def land_and_disarm(drone: System, ws=None):
    try:
        log.info("Land requested")
        await drone.action.land()
        async for ls in drone.telemetry.landed_state():
            from mavsdk.telemetry import LandedState
            if ls == LandedState.ON_GROUND:
                break
            await asyncio.sleep(0.2)
        try:
            await drone.action.disarm()
        except Exception:
            pass
        if ws:
            await ws.send(json.dumps({"status": "landed"}))
    except Exception:
        log.exception("land_and_disarm failed")
        if ws:
            await ws.send(json.dumps({"status": "land_failed"}))

async def handle_client(ws, drone: System, stop_event: asyncio.Event):
    """
    Single-argument handler for websockets.serve compatibility.
    Logs incoming messages and updates latest_cmd.
    """
    clients.add(ws)
    peer = ws.remote_address if hasattr(ws, "remote_address") else "unknown"
    log.info(f"WS client connected: {peer}")

    try:
        async for raw in ws:
            log.info(f"WS recv: {raw}")
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                await ws.send(json.dumps({"error": "invalid_json"}))
                continue

            t = data.get("type", "").lower()
            if t in ("velocity", "manual_control", "cmd", ""):
                # Accept either top-level vx/vy/vz/yaw or under "command"
                vx = data.get("vx")
                vy = data.get("vy")
                vz = data.get("vz")
                yaw = data.get("yaw")
                # Support nested "command": {vx, vy,...}
                cmd_obj = data.get("command") or data.get("payload") or {}
                async with cmd_lock:
                    if vx is not None: latest_cmd["vx"] = float(vx)
                    if vy is not None: latest_cmd["vy"] = float(vy)
                    if vz is not None: latest_cmd["vz"] = float(vz)
                    if yaw is not None: latest_cmd["yaw"] = float(yaw)
                    # nested
                    if isinstance(cmd_obj, dict):
                        if "vx" in cmd_obj: latest_cmd["vx"] = float(cmd_obj["vx"])
                        if "vy" in cmd_obj: latest_cmd["vy"] = float(cmd_obj["vy"])
                        if "vz" in cmd_obj: latest_cmd["vz"] = float(cmd_obj["vz"])
                        if "yaw" in cmd_obj: latest_cmd["yaw"] = float(cmd_obj["yaw"])
                # ack back current cmd
                async with cmd_lock:
                    await ws.send(json.dumps({"status": "ok", "current": latest_cmd}))
            elif t == "prime":
                await ws.send(json.dumps({"status": "primed"}))
            elif t == "arm_takeoff":
                alt = float(data.get("alt", 2.0))
                asyncio.create_task(arm_and_takeoff(drone, alt, ws))
                await ws.send(json.dumps({"status": "arming_takeoff_started", "alt": alt}))
            elif t == "land":
                asyncio.create_task(land_and_disarm(drone, ws))
                await ws.send(json.dumps({"status": "land_started"}))
            else:
                await ws.send(json.dumps({"error": "unknown_type", "type_received": t}))
    except websockets.exceptions.ConnectionClosed:
        log.info("WS client disconnected")
    except Exception:
        log.exception("Exception in WS handler")
    finally:
        clients.discard(ws)

async def main():
    stop_event = asyncio.Event()
    drone = await mavsdk_connect()

    # Optionally log some telemetry hints (first telemetry values)
    try:
        # print vehicle type and a sample position once
        async for st in drone.telemetry.health():
            log.info(f"Telemetry health: {st}")
            break
    except Exception:
        log.debug("Unable to fetch health for log - continuing")

    # start offboard loop
    offboard_task = asyncio.create_task(offboard_loop(drone, stop_event))

    # single-arg handler wrapper bound with drone & stop_event
    async def single_arg_handler(ws):
        await handle_client(ws, drone, stop_event)

    # start websockets server
    server = await websockets.serve(single_arg_handler, WS_LISTEN_HOST, WS_LISTEN_PORT)
    log.info(f"WebSocket server listening on ws://{WS_LISTEN_HOST}:{WS_LISTEN_PORT}")

    # graceful shutdown handlers
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop_event.set)

    await stop_event.wait()
    log.info("Shutting down...")

    server.close()
    await server.wait_closed()

    offboard_task.cancel()
    try:
        await offboard_task
    except asyncio.CancelledError:
        pass

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log.info("Interrupted by user")
    except Exception:
        log.exception("Fatal error in main")
        traceback.print_exc()
