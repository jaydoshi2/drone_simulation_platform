from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from process_manager import start_simulation, stop_simulation, get_simulation_status
import asyncio
import json
import os
import websockets
from typing import Dict, Any


app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get(
        "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
    ).split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

progress_clients = set()
offboard_result_clients = {}  # {websocket: True}

# Command model
class DroneCommand(BaseModel):
    command: str
    altitude: float = None
    speed: float = None
    direction: str = None
    rate: float = None

class StartOffboardRequest(BaseModel):
    addr: str = "udp://:14540"  # Updated to match PX4 SITL default
    L: float = 20.0
    speed: float = 0.5
    z: float = 2.0
    pid: Dict[str, Any]  # only the 9 keys


# ============================================================================
# HELPER: Send commands to unified control server
# ============================================================================

async def send_to_unified_server(message: dict):
    """Send a message to the unified control server via WebSocket"""
    try:
        async with websockets.connect("ws://localhost:8765") as ws:
            await ws.send(json.dumps(message))
            response = await ws.recv()
            return json.loads(response)
    except Exception as e:
        return {"error": str(e), "message": "Failed to connect to control server"}


# ============================================================================
# SIMULATION MANAGEMENT
# ============================================================================

@app.post('/create_model')
async def create_model():
    status = get_simulation_status()
    if status['running']:
        return JSONResponse({"status": "already running"}, status_code=200)
    
    asyncio.create_task(start_simulation(progress_callback))
    return {"status": "starting"}


@app.post('/stop_model')
async def stop_model():
    stop_simulation()
    return {"status": "stopped"}


@app.get('/status')
def status():
    return get_simulation_status()


@app.websocket("/ws/progress")
async def progress_websocket(websocket: WebSocket):
    await websocket.accept()
    progress_clients.add(websocket)
    # Late joiners (page reload, reconnect through the gateway) get the current state at once
    current = get_simulation_status()
    if current.get("running"):
        await websocket.send_json({
            "stage": current.get("stage", ""),
            "progress": current.get("progress", 0),
            "message": "Simulation running" if current.get("progress") == 100 else "Starting...",
        })
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        progress_clients.discard(websocket)


# ============================================================================
# UNIFIED CONTROL SERVER ENDPOINTS
# ============================================================================

@app.post("/switch_mode")
async def switch_mode(mode: str):
    """
    Switch control mode in unified server
    
    Args:
        mode: "IDLE", "MANUAL", or "PID"
    """
    return await send_to_unified_server({
        "type": "switch_mode",
        "mode": mode.upper()
    })


@app.post("/manual_control")
async def manual_control(vx: float = 0, vy: float = 0, vz: float = 0, yaw: float = 0):
    """Send manual control command (must be in MANUAL mode)"""
    return await send_to_unified_server({
        "type": "velocity",
        "vx": vx,
        "vy": vy,
        "vz": vz,
        "yaw": yaw
    })


@app.post("/arm_takeoff")
async def arm_takeoff(altitude: float = 2.0):
    """Arm and takeoff to specified altitude"""
    return await send_to_unified_server({
        "type": "arm_takeoff",
        "alt": altitude
    })


@app.post("/land")
async def land():
    """Land and disarm"""
    return await send_to_unified_server({
        "type": "land"
    })


@app.post("/start_offboard")
async def start_offboard(req: StartOffboardRequest):
    """
    Start PID autonomous mission via unified control server
    
    This will:
    1. Apply PID parameters
    2. Arm and takeoff
    3. Switch to PID mode automatically
    4. Fly A→B
    5. Broadcast result when complete
    """
    return await send_to_unified_server({
        "type": "start_pid",
        "L": req.L,
        "speed": req.speed,
        "z": req.z,
        "pid": req.pid
    })


@app.post("/stop_offboard")
async def stop_offboard():
    """Stop PID mission and return to IDLE"""
    return await send_to_unified_server({
        "type": "stop_pid"
    })


@app.get("/control_status")
async def get_control_status():
    """Get current control mode and status from unified server"""
    return await send_to_unified_server({
        "type": "get_status"
    })


# ============================================================================
# OFFBOARD RESULT WEBSOCKET (for PID completion notifications)
# ============================================================================

@app.websocket("/ws/offboard_result")
async def offboard_result_websocket(websocket: WebSocket):
    """
    WebSocket for receiving PID mission completion results
    Connects to unified control server and forwards messages
    """
    await websocket.accept()
    offboard_result_clients[websocket] = True
    
    try:
        # Connect to unified control server
        async with websockets.connect("ws://localhost:8765") as server_ws:
            # Forward messages from server to client
            async def forward_messages():
                try:
                    async for message in server_ws:
                        data = json.loads(message)
                        # Forward PID completion messages
                        if data.get("type") == "pid_complete":
                            await websocket.send_text(json.dumps({
                                "type": "offboard_complete",
                                "result": data.get("result", {})
                            }))
                except Exception:
                    pass
            
            # Keep connection alive
            async def keep_alive():
                try:
                    while True:
                        await websocket.receive_text()
                except Exception:
                    pass
            
            await asyncio.gather(
                forward_messages(),
                keep_alive(),
                return_exceptions=True
            )
    
    except Exception as e:
        print(f"Offboard result WS error: {e}")
    finally:
        offboard_result_clients.pop(websocket, None)


# ============================================================================
# LEGACY DRONE COMMAND ENDPOINT (for backward compatibility)
# ============================================================================

from frontend_bridge import get_bridge

@app.post("/drone_command")
async def drone_command(cmd: DroneCommand):
    """
    Legacy drone command endpoint using frontend_bridge
    (Keep this for any existing integrations)
    """
    bridge = get_bridge()

    if cmd.command == "arm":
        bridge.set_arm(True)
        return {"status": "success", "command": "arm"}

    if cmd.command == "disarm":
        bridge.set_arm(False)
        return {"status": "success", "command": "disarm"}

    if cmd.command == "move":
        # Simple direction mapping (NED):
        speed = cmd.speed or 0.5
        vx = vy = vz = 0.0
        if cmd.direction == "forward":
            vx = speed
        elif cmd.direction == "backward":
            vx = -speed
        elif cmd.direction == "right":
            vy = speed
        elif cmd.direction == "left":
            vy = -speed
        elif cmd.direction == "down":
            vz = speed
        elif cmd.direction == "up":
            vz = -speed

        bridge.set_velocity(vx, vy, vz, 0.0)
        return {"status": "success", "command": "move", "vx": vx, "vy": vy, "vz": vz}

    if cmd.command == "yaw":
        rate_deg = cmd.rate or 30.0
        yawspeed = (rate_deg * 3.1415926535) / 180.0
        if cmd.direction == "left":
            yawspeed = -yawspeed
        bridge.set_velocity(0.0, 0.0, 0.0, yawspeed)
        return {"status": "success", "command": "yaw", "yawspeed": yawspeed}

    if cmd.command == "stop":
        bridge.stop()
        return {"status": "success", "command": "stop"}

    return {"status": "error", "message": f"Unknown command: {cmd.command}"}


# ============================================================================
# PROGRESS CALLBACK
# ============================================================================

async def progress_callback(stage: str, progress: int, message: str):
    dead = []
    data = {"stage": stage, "progress": progress, "message": message}
    
    for ws in progress_clients:
        try:
            await ws.send_json(data)
        except:
            dead.append(ws)
    
    for d in dead:
        progress_clients.discard(d)