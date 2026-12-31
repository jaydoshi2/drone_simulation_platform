#!/usr/bin/env python3
"""
Unified MAVSDK Control Server

Supports two modes:
1. MANUAL: WebSocket-based keyboard/manual control
2. PID: Autonomous path-following with PID tuning

Only one mode can be active at a time. Switching modes automatically 
stops the previous mode and starts the new one.
"""

import asyncio
import json
import logging
import signal
import time
import csv
import math
from enum import Enum
from pathlib import Path
from typing import Dict, Any, Optional, Callable
from dataclasses import dataclass

from mavsdk import System
from mavsdk.offboard import VelocityBodyYawspeed, VelocityNedYaw, OffboardError
from mavsdk.telemetry import LandedState
import websockets

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("unified_control_server")

# ============================================================================
# CONFIGURATION
# ============================================================================

WS_LISTEN_HOST = "0.0.0.0"
WS_LISTEN_PORT = 8765
# PX4 SITL connection - matches your setup
# If using SITL: udp://:14540 (receive on this port)
# If PX4 shows "remote port 14550": udp://:14541
MAVSDK_ADDRESS = "udp://:14550"  # Default PX4 SITL address

# Default PX4 parameters for PID control
DEFAULT_PARAMS = {
    "MC_ROLLRATE_D": 0.0004,
    "MC_ROLLRATE_I": 0.1517478377,
    "MC_ROLLRATE_K": 1.0,
    "MC_ROLLRATE_MAX": 220.0,
    "MC_ROLLRATE_P": 0.1188757867,
    "MC_ROLL_P": 6.5,
    "MC_PITCHRATE_D": 0.0022075023,
    "MC_PITCHRATE_I": 0.1488969028,
    "MC_PITCHRATE_K": 1.0,
    "MC_PITCHRATE_MAX": 220.0,
    "MC_PITCHRATE_P": 0.1118865386,
    "MC_PITCH_P": 6.5,
    "MC_YAWRATE_D": 0.0021977148,
    "MC_YAWRATE_FF": 0.0,
    "MC_YAWRATE_I": 0.1840464324,
    "MC_YAWRATE_K": 1.0,
    "MC_YAWRATE_MAX": 200.0,
    "MC_YAWRATE_P": 0.1885405630,
    "MC_YAW_P": 5.0648498535,
    "MPC_XY_VEL_D_ACC": 0.2,
    "MPC_XY_VEL_I_ACC": 0.4,
    "MPC_XY_VEL_P_ACC": 1.8,
    "MPC_XY_VEL_MAX": 12.0,
    "MPC_Z_VEL_D_ACC": 0.0,
    "MPC_Z_VEL_I_ACC": 2.0,
    "MPC_Z_VEL_P_ACC": 4.0,
    "MPC_Z_VEL_MAX_DN": 1.5,
    "MPC_Z_VEL_MAX_UP": 3.0,
}

# ============================================================================
# CONTROL MODES
# ============================================================================

class ControlMode(Enum):
    IDLE = "idle"
    MANUAL = "manual"
    PID = "pid"

@dataclass
class ManualCommand:
    vx: float = 0.0
    vy: float = 0.0
    vz: float = 0.0
    yaw: float = 0.0

@dataclass
class PIDMission:
    L: float  # Distance to travel
    speed: float  # Speed in m/s
    z_hold: float  # Altitude
    params: Dict[str, float]  # PID parameters
    start_pos: Optional[tuple] = None  # (north, east) starting position
    callback: Optional[Callable] = None  # Completion callback

# ============================================================================
# GLOBAL STATE
# ============================================================================

class ControlState:
    def __init__(self):
        self.mode = ControlMode.IDLE
        self.manual_cmd = ManualCommand()
        self.pid_mission: Optional[PIDMission] = None
        self.drone: Optional[System] = None
        self.offboard_active = False
        self.ws_clients = set()
        self.cmd_lock = asyncio.Lock()
        self.mode_lock = asyncio.Lock()
        self.stop_event = asyncio.Event()
        
        # PID trial logging
        self.pid_log_file = None
        self.pid_csv_writer = None
        self.pid_start_time = None
        self.pid_max_xte = 0.0
        self.pid_settled_time = None

state = ControlState()

# ============================================================================
# MAVSDK CONNECTION & UTILITIES
# ============================================================================

async def connect_drone():
    """Connect to PX4 via MAVSDK"""
    drone = System()
    log.info(f"Connecting MAVSDK -> {MAVSDK_ADDRESS}")
    await drone.connect(system_address=MAVSDK_ADDRESS)
    
    log.info("Waiting for MAVSDK system discovery...")
    async for conn_state in drone.core.connection_state():
        if conn_state.is_connected:
            log.info("✓ MAVSDK: connected to vehicle")
            break
        await asyncio.sleep(0.1)
    
    # Log initial health
    try:
        async for health in drone.telemetry.health():
            log.info(f"Vehicle health: {health}")
            break
    except Exception:
        log.debug("Unable to fetch initial health")
    
    return drone

_reconnect_lock = asyncio.Lock()

def _mavsdk_server_alive(drone: Optional[System]) -> bool:
    proc = getattr(drone, "_server_process", None) if drone else None
    return proc is not None and proc.poll() is None

async def ensure_drone() -> System:
    """Return a working MAVSDK System, restarting mavsdk_server if it has died.

    The Python API talks gRPC to a mavsdk_server child process; if that process
    exits, every action fails with 'failed to connect ... :50051'.
    """
    async with _reconnect_lock:
        if _mavsdk_server_alive(state.drone):
            return state.drone
        proc = getattr(state.drone, "_server_process", None)
        log.error(f"mavsdk_server is not running (exit code "
                  f"{proc.poll() if proc else 'n/a'}) - reconnecting MAVSDK")
        state.offboard_active = False
        state.drone = await connect_drone()
        return state.drone

async def wait_armable(drone: System):
    """Wait until drone is ready to arm"""
    async for health in drone.telemetry.health():
        if (health.is_global_position_ok and 
            health.is_home_position_ok and 
            health.is_gyrometer_calibration_ok and 
            health.is_accelerometer_calibration_ok and 
            health.is_magnetometer_calibration_ok):
            return
        await asyncio.sleep(0.2)

async def apply_params(drone: System, params: dict):
    """Apply PX4 parameters"""
    log.info(f"Applying {len(params)} parameters...")
    for k, v in params.items():
        try:
            await drone.param.set_param_float(k, float(v))
        except Exception as e:
            log.warning(f"Failed to set {k}={v}: {e}")
        await asyncio.sleep(0.01)
    log.info("✓ Parameters applied")

# ============================================================================
# ARM/TAKEOFF/LAND
# ============================================================================

async def arm_and_takeoff(drone: System, alt: float):
    """Arm and takeoff to specified altitude"""
    log.info(f"Arming and taking off to {alt}m...")
    
    # Arm
    await drone.action.arm()
    await asyncio.sleep(1)
    
    # Takeoff
    await drone.action.set_takeoff_altitude(alt)
    await drone.action.takeoff()
    
    # Wait for altitude
    async for pv in drone.telemetry.position_velocity_ned():
        z = -pv.position.down_m
        if z >= alt - 0.2:
            log.info(f"✓ Reached altitude {z:.1f}m")
            break
        await asyncio.sleep(0.2)
    
    # Start offboard mode
    await drone.offboard.set_velocity_body(VelocityBodyYawspeed(0.0, 0.0, 0.0, 0.0))
    await drone.offboard.start()
    state.offboard_active = True
    log.info("✓ OFFBOARD MODE ACTIVE")

async def land_and_disarm(drone: System):
    """Land and disarm the drone"""
    log.info("Landing...")
    
    # Stop offboard if active
    if state.offboard_active:
        try:
            await drone.offboard.set_velocity_body(VelocityBodyYawspeed(0.0, 0.0, 0.0, 0.0))
            await asyncio.sleep(0.1)
            await drone.offboard.stop()
            state.offboard_active = False
        except Exception as e:
            log.debug(f"Offboard stop: {e}")
    
    # Land
    await drone.action.land()
    
    # Wait for landing
    async for ls in drone.telemetry.landed_state():
        if ls == LandedState.ON_GROUND:
            break
        await asyncio.sleep(0.2)
    
    # Disarm
    try:
        await drone.action.disarm()
        log.info("✓ Landed and disarmed")
    except Exception as e:
        log.debug(f"Disarm: {e}")

# ============================================================================
# MODE SWITCHING
# ============================================================================

async def switch_to_mode(new_mode: ControlMode):
    """Switch control mode - stops current mode and starts new one"""
    async with state.mode_lock:
        if state.mode == new_mode:
            log.info(f"Already in {new_mode.value} mode")
            return
        
        old_mode = state.mode
        log.info(f"Switching mode: {old_mode.value} -> {new_mode.value}")
        
        # Stop current mode
        if old_mode == ControlMode.MANUAL:
            await stop_manual_mode()
        elif old_mode == ControlMode.PID:
            await stop_pid_mode()
        
        # Start new mode
        state.mode = new_mode
        
        if new_mode == ControlMode.MANUAL:
            await start_manual_mode()
        elif new_mode == ControlMode.PID:
            await start_pid_mode()
        
        log.info(f"✓ Mode switched to {new_mode.value}")
        
        # Notify all websocket clients
        await broadcast_status()

async def start_manual_mode():
    """Initialize manual control mode"""
    log.info("Starting MANUAL control mode")
    async with state.cmd_lock:
        state.manual_cmd = ManualCommand()

async def stop_manual_mode():
    """Stop manual control mode"""
    log.info("Stopping MANUAL control mode")
    async with state.cmd_lock:
        state.manual_cmd = ManualCommand()

async def start_pid_mode():
    """Initialize PID control mode"""
    log.info("Starting PID control mode")
    if not state.pid_mission:
        log.warning("No PID mission configured")

async def stop_pid_mode():
    """Stop PID control mode"""
    log.info("Stopping PID control mode")
    if state.pid_log_file:
        state.pid_log_file.close()
        state.pid_log_file = None
    state.pid_mission = None

# ============================================================================
# OFFBOARD CONTROL LOOP
# ============================================================================

async def offboard_loop():
    """
    Main offboard loop - sends setpoints based on current control mode
    Runs at 20Hz
    """
    SEND_HZ = 20.0
    period = 1.0 / SEND_HZ
    
    while not state.stop_event.is_set():
        try:
            if not state.drone or not state.offboard_active:
                await asyncio.sleep(period)
                continue
            
            # Get command based on current mode
            if state.mode == ControlMode.MANUAL:
                await send_manual_command()
            elif state.mode == ControlMode.PID:
                await send_pid_command()
            else:
                # IDLE - send zero velocity
                await state.drone.offboard.set_velocity_body(
                    VelocityBodyYawspeed(0.0, 0.0, 0.0, 0.0)
                )
            
        except Exception as e:
            log.debug(f"Offboard loop error: {e}")
        
        await asyncio.sleep(period)

async def send_manual_command():
    """Send manual control command"""
    async with state.cmd_lock:
        cmd = state.manual_cmd
        try:
            await state.drone.offboard.set_velocity_body(
                VelocityBodyYawspeed(
                    float(cmd.vx),
                    float(cmd.vy),
                    float(cmd.vz),
                    float(cmd.yaw)
                )
            )
        except Exception as e:
            log.debug(f"Send manual command error: {e}")

async def send_pid_command():
    """Send PID control command and log data"""
    if not state.pid_mission:
        return
    
    mission = state.pid_mission
    
    try:
        # Get current position
        async for pv in state.drone.telemetry.position_velocity_ned():
            n = pv.position.north_m
            e = pv.position.east_m
            d = pv.position.down_m
            
            # Calculate relative position from start
            if mission.start_pos:
                n_rel = n - mission.start_pos[0]
                e_rel = e - mission.start_pos[1]
            else:
                n_rel, e_rel = n, e
            
            # Calculate cross-track error
            A = (0.0, 0.0)
            B = (mission.L, 0.0)
            xte = cross_track_error((n_rel, e_rel), A, B)
            state.pid_max_xte = max(state.pid_max_xte, abs(xte))
            
            # Log to CSV
            if state.pid_csv_writer and state.pid_start_time:
                t = time.time() - state.pid_start_time
                state.pid_csv_writer.writerow([
                    t, n, e, d, 
                    pv.velocity.north_m_s, 
                    pv.velocity.east_m_s, 
                    xte
                ])
            
            # Calculate velocity command
            remaining = mission.L - n_rel
            if remaining <= 0.25:
                # Reached target - stop PID mission
                log.info("✓ PID mission complete")
                await finish_pid_mission()
                vN = 0.0
            else:
                vN = min(mission.speed, max(0.0, remaining))
            
            vE = 0.0
            
            # Send NED velocity command
            await state.drone.offboard.set_velocity_ned(
                VelocityNedYaw(vN, vE, 0.0, 0.0)
            )
            break
            
    except Exception as e:
        log.debug(f"Send PID command error: {e}")

def cross_track_error(p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    """Calculate cross-track error from point p to line a->b"""
    ax, ay = a
    bx, by = b
    px, py = p
    abx, aby = (bx - ax), (by - ay)
    apx, apy = (px - ax), (py - ay)
    ab2 = abx*abx + aby*aby
    if ab2 < 1e-6:
        return 0.0
    cross = abx*apy - aby*apx
    return cross / math.sqrt(ab2)

async def finish_pid_mission():
    """Complete PID mission and return to idle"""
    duration = time.time() - state.pid_start_time if state.pid_start_time else 0
    
    result = {
        "status": "complete",
        "max_xte_m": round(state.pid_max_xte, 4),
        "duration_s": round(duration, 2),
        "distance_m": state.pid_mission.L,
        "speed_mps": state.pid_mission.speed,
        "altitude_m": state.pid_mission.z_hold
    }
    
    log.info(f"PID Result: {result}")
    
    # Call completion callback
    if state.pid_mission and state.pid_mission.callback:
        try:
            await state.pid_mission.callback(result)
        except Exception as e:
            log.error(f"PID callback error: {e}")
    
    # Broadcast result to websocket clients
    await broadcast_message({
        "type": "pid_complete",
        "result": result
    })
    
    # Switch back to idle
    await switch_to_mode(ControlMode.IDLE)

# ============================================================================
# WEBSOCKET SERVER
# ============================================================================

async def handle_websocket_client(ws):
    """Handle individual WebSocket client connection"""
    state.ws_clients.add(ws)
    peer = ws.remote_address if hasattr(ws, "remote_address") else "unknown"
    log.info(f"WebSocket client connected: {peer}")
    
    # Send current status
    await ws.send(json.dumps({
        "type": "status",
        "mode": state.mode.value,
        "offboard_active": state.offboard_active
    }))
    
    try:
        async for raw in ws:
            log.info(f"WS recv: {raw}")
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                await ws.send(json.dumps({"error": "invalid_json"}))
                continue
            
            msg_type = data.get("type", "").lower()
            
            # Handle different message types
            if msg_type in ("velocity", "manual_control", "cmd"):
                await handle_manual_control(ws, data)
            
            elif msg_type == "switch_mode":
                mode_name = data.get("mode", "").upper()
                try:
                    new_mode = ControlMode[mode_name]
                    await switch_to_mode(new_mode)
                    await ws.send(json.dumps({
                        "status": "ok",
                        "mode": new_mode.value
                    }))
                except KeyError:
                    await ws.send(json.dumps({
                        "error": "invalid_mode",
                        "valid_modes": [m.value for m in ControlMode]
                    }))
            
            elif msg_type == "arm_takeoff":
                alt = float(data.get("alt", 2.0))
                asyncio.create_task(handle_arm_takeoff(ws, alt))
            
            elif msg_type == "land":
                asyncio.create_task(handle_land(ws))
            
            elif msg_type == "start_pid":
                await handle_start_pid(ws, data)
            
            elif msg_type == "stop_pid":
                await switch_to_mode(ControlMode.IDLE)
                await ws.send(json.dumps({"status": "ok", "message": "PID stopped"}))
            
            elif msg_type == "get_status":
                await ws.send(json.dumps({
                    "type": "status",
                    "mode": state.mode.value,
                    "offboard_active": state.offboard_active,
                    "manual_cmd": {
                        "vx": state.manual_cmd.vx,
                        "vy": state.manual_cmd.vy,
                        "vz": state.manual_cmd.vz,
                        "yaw": state.manual_cmd.yaw
                    }
                }))
            
            else:
                await ws.send(json.dumps({
                    "error": "unknown_type",
                    "type_received": msg_type
                }))
    
    except websockets.exceptions.ConnectionClosed:
        log.info(f"WebSocket client disconnected: {peer}")
    except Exception as e:
        log.exception(f"WebSocket handler error: {e}")
    finally:
        state.ws_clients.discard(ws)

async def handle_manual_control(ws, data):
    """Handle manual control velocity command"""
    if state.mode != ControlMode.MANUAL:
        await ws.send(json.dumps({
            "error": "not_in_manual_mode",
            "current_mode": state.mode.value
        }))
        return
    
    # Extract velocity values
    vx = data.get("vx")
    vy = data.get("vy")
    vz = data.get("vz")
    yaw = data.get("yaw")
    
    # Support nested command object
    cmd_obj = data.get("command") or data.get("payload") or {}
    
    async with state.cmd_lock:
        if vx is not None:
            state.manual_cmd.vx = float(vx)
        if vy is not None:
            state.manual_cmd.vy = float(vy)
        if vz is not None:
            state.manual_cmd.vz = float(vz)
        if yaw is not None:
            state.manual_cmd.yaw = float(yaw)
        
        if isinstance(cmd_obj, dict):
            if "vx" in cmd_obj:
                state.manual_cmd.vx = float(cmd_obj["vx"])
            if "vy" in cmd_obj:
                state.manual_cmd.vy = float(cmd_obj["vy"])
            if "vz" in cmd_obj:
                state.manual_cmd.vz = float(cmd_obj["vz"])
            if "yaw" in cmd_obj:
                state.manual_cmd.yaw = float(cmd_obj["yaw"])
        
        current = {
            "vx": state.manual_cmd.vx,
            "vy": state.manual_cmd.vy,
            "vz": state.manual_cmd.vz,
            "yaw": state.manual_cmd.yaw
        }
    
    await ws.send(json.dumps({"status": "ok", "current": current}))

async def handle_arm_takeoff(ws, alt: float):
    """Handle arm and takeoff request"""
    try:
        await ws.send(json.dumps({
            "status": "arming_takeoff_started",
            "alt": alt
        }))
        
        drone = await ensure_drone()
        await wait_armable(drone)
        await arm_and_takeoff(drone, alt)
        
        await ws.send(json.dumps({
            "status": "armed_takeoff_complete",
            "alt": alt
        }))
    except Exception as e:
        log.exception("Arm/takeoff failed")
        await ws.send(json.dumps({
            "status": "arm_takeoff_failed",
            "error": str(e)
        }))

async def handle_land(ws):
    """Handle land request"""
    try:
        await ws.send(json.dumps({"status": "land_started"}))
        await land_and_disarm(await ensure_drone())
        await ws.send(json.dumps({"status": "landed"}))
    except Exception as e:
        log.exception("Land failed")
        await ws.send(json.dumps({
            "status": "land_failed",
            "error": str(e)
        }))

async def handle_start_pid(ws, data):
    """Handle start PID mission request"""
    try:
        # Extract parameters
        L = float(data.get("L", 20.0))
        speed = float(data.get("speed", 0.5))
        z_hold = float(data.get("z", 2.0))
        pid_overrides = data.get("pid", {})
        
        # Build parameters
        params = dict(DEFAULT_PARAMS)
        allowed = {
            "MC_ROLLRATE_P", "MC_ROLLRATE_I", "MC_ROLLRATE_D",
            "MC_PITCHRATE_P", "MC_PITCHRATE_I", "MC_PITCHRATE_D",
            "MC_YAWRATE_P", "MC_YAWRATE_I", "MC_YAWRATE_D",
        }
        for k, v in pid_overrides.items():
            if k in allowed:
                params[k] = float(v)
        
        # Apply parameters
        await apply_params(await ensure_drone(), params)
        
        # Wait for armable
        await wait_armable(state.drone)
        
        # Takeoff
        await arm_and_takeoff(state.drone, z_hold)
        
        # Capture starting position
        async for pv in state.drone.telemetry.position_velocity_ned():
            start_pos = (pv.position.north_m, pv.position.east_m)
            break
        
        # Create mission
        state.pid_mission = PIDMission(
            L=L,
            speed=speed,
            z_hold=z_hold,
            params=params,
            start_pos=start_pos
        )
        
        # Initialize logging
        state.pid_start_time = time.time()
        state.pid_max_xte = 0.0
        state.pid_settled_time = None
        
        # Setup CSV logging if requested
        outfile = data.get("outfile")
        if outfile:
            outfile_path = Path(outfile)
            outfile_path.parent.mkdir(parents=True, exist_ok=True)
            state.pid_log_file = outfile_path.open("w", newline="")
            state.pid_csv_writer = csv.writer(state.pid_log_file)
            state.pid_csv_writer.writerow([
                "t_s", "north_m", "east_m", "down_m", 
                "vN_mps", "vE_mps", "xte_m"
            ])
        
        # Switch to PID mode
        await switch_to_mode(ControlMode.PID)
        
        await ws.send(json.dumps({
            "status": "ok",
            "message": "PID mission started",
            "L": L,
            "speed": speed,
            "altitude": z_hold
        }))
        
    except Exception as e:
        log.exception("Start PID failed")
        await ws.send(json.dumps({
            "status": "error",
            "error": str(e)
        }))

async def broadcast_status():
    """Broadcast current status to all connected clients"""
    if not state.ws_clients:
        return
    
    message = json.dumps({
        "type": "status",
        "mode": state.mode.value,
        "offboard_active": state.offboard_active
    })
    
    dead_clients = set()
    for client in state.ws_clients:
        try:
            await client.send(message)
        except Exception:
            dead_clients.add(client)
    
    # Remove dead clients
    state.ws_clients -= dead_clients

async def broadcast_message(message: dict):
    """Broadcast a message to all connected clients"""
    if not state.ws_clients:
        return
    
    msg_str = json.dumps(message)
    dead_clients = set()
    
    for client in state.ws_clients:
        try:
            await client.send(msg_str)
        except Exception:
            dead_clients.add(client)
    
    state.ws_clients -= dead_clients

# ============================================================================
# MAIN
# ============================================================================

async def main():
    """Main entry point"""
    log.info("=" * 60)
    log.info("UNIFIED MAVSDK CONTROL SERVER")
    log.info("=" * 60)
    
    # Connect to drone
    state.drone = await connect_drone()
    
    # Start offboard loop
    offboard_task = asyncio.create_task(offboard_loop())
    log.info("✓ Offboard loop started")
    
    # Start WebSocket server
    server = await websockets.serve(
        handle_websocket_client,
        WS_LISTEN_HOST,
        WS_LISTEN_PORT
    )
    log.info(f"✓ WebSocket server listening on ws://{WS_LISTEN_HOST}:{WS_LISTEN_PORT}")
    
    # Setup signal handlers
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, state.stop_event.set)
    
    log.info("=" * 60)
    log.info("SERVER READY")
    log.info("=" * 60)
    log.info(f"Current mode: {state.mode.value}")
    log.info("Send WebSocket messages to control the drone")
    log.info("Press Ctrl+C to shutdown")
    log.info("=" * 60)
    
    # Wait for stop signal
    await state.stop_event.wait()
    
    log.info("Shutting down...")
    
    # Stop offboard and land if active
    if state.offboard_active and state.drone:
        try:
            await land_and_disarm(state.drone)
        except Exception as e:
            log.error(f"Shutdown landing error: {e}")
    
    # Close WebSocket server
    server.close()
    await server.wait_closed()
    
    # Cancel offboard task
    offboard_task.cancel()
    try:
        await offboard_task
    except asyncio.CancelledError:
        pass
    
    # Close PID log file if open
    if state.pid_log_file:
        state.pid_log_file.close()
    
    log.info("✓ Shutdown complete")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log.info("Interrupted by user")
    except Exception:
        log.exception("Fatal error in main")