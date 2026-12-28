#!/usr/bin/env python3
"""
FastAPI Integration for MAVSDK Manual Control

Add these endpoints to your main.py to enable MAVSDK-based manual control
"""

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
import asyncio
from mavsdk import System
from mavsdk.offboard import (OffboardError, VelocityNedYaw)

# Global controller instance
drone_controller = None


class MAVSDKController:
    def __init__(self, system_addr="udp://:14540"):
        self.drone = System()
        self.system_addr = system_addr
        self.is_flying = False
        self.control_task = None
        
        # Velocity state
        self.vx = 0.0
        self.vy = 0.0
        self.vz = 0.0
        self.yaw = 0.0
        
        self.speed = 1.0
        self.yaw_rate = 30.0
        
    async def connect(self):
        """Connect to drone"""
        await self.drone.connect(system_address=self.system_addr)
        async for state in self.drone.core.connection_state():
            if state.is_connected:
                return True
        return False
        
    async def arm(self):
        """Arm the drone"""
        await self.drone.action.arm()
        
    async def disarm(self):
        """Disarm the drone"""
        await self.drone.action.disarm()
        
    async def start_offboard(self):
        """Start offboard mode"""
        # Send initial setpoint
        await self.drone.offboard.set_velocity_ned(
            VelocityNedYaw(0.0, 0.0, 0.0, 0.0)
        )
        
        try:
            await self.drone.offboard.start()
            self.is_flying = True
            
            # Start control loop
            self.control_task = asyncio.create_task(self.control_loop())
            
        except OffboardError as e:
            raise HTTPException(status_code=500, detail=f"Offboard start failed: {e}")
            
    async def stop_offboard(self):
        """Stop offboard mode"""
        self.is_flying = False
        
        if self.control_task:
            await self.control_task
            
        try:
            await self.drone.offboard.stop()
        except OffboardError as e:
            print(f"Warning: {e}")
            
    async def control_loop(self):
        """Send velocity commands continuously"""
        while self.is_flying:
            await self.drone.offboard.set_velocity_ned(
                VelocityNedYaw(self.vx, self.vy, self.vz, self.yaw)
            )
            await asyncio.sleep(0.05)  # 20 Hz
            
    def set_velocity(self, vx=0.0, vy=0.0, vz=0.0, yaw=0.0):
        """Set velocity command"""
        self.vx = vx
        self.vy = vy
        self.vz = vz
        self.yaw = yaw


# =====================================
# FASTAPI ENDPOINTS
# =====================================

class ManualCommand(BaseModel):
    command: str
    speed: float = 1.0
    yaw_rate: float = 30.0


# Initialize controller
async def init_controller():
    global drone_controller
    if drone_controller is None:
        drone_controller = MAVSDKController("udp://:14540")
        await drone_controller.connect()
    return drone_controller


# Add these to your FastAPI app

# @app.post("/manual/arm")
async def manual_arm():
    """Arm the drone"""
    controller = await init_controller()
    await controller.arm()
    return {"status": "success", "message": "Armed"}


# @app.post("/manual/disarm")
async def manual_disarm():
    """Disarm the drone"""
    controller = await init_controller()
    await controller.disarm()
    return {"status": "success", "message": "Disarmed"}


# @app.post("/manual/start")
async def manual_start():
    """Start manual control (offboard mode)"""
    controller = await init_controller()
    await controller.start_offboard()
    return {"status": "success", "message": "Manual control started"}


# @app.post("/manual/stop")
async def manual_stop():
    """Stop manual control (offboard mode)"""
    controller = await init_controller()
    await controller.stop_offboard()
    return {"status": "success", "message": "Manual control stopped"}


# @app.post("/manual/command")
async def manual_command(cmd: ManualCommand):
    """Send manual control command"""
    controller = await init_controller()
    
    if not controller.is_flying:
        raise HTTPException(status_code=400, detail="Manual control not started. Call /manual/start first")
    
    speed = cmd.speed
    yaw_rate_rad = (cmd.yaw_rate * 3.14159) / 180.0
    
    if cmd.command == "forward":
        controller.set_velocity(vx=speed, vy=0, vz=0, yaw=0)
        
    elif cmd.command == "backward":
        controller.set_velocity(vx=-speed, vy=0, vz=0, yaw=0)
        
    elif cmd.command == "left":
        controller.set_velocity(vx=0, vy=-speed, vz=0, yaw=0)
        
    elif cmd.command == "right":
        controller.set_velocity(vx=0, vy=speed, vz=0, yaw=0)
        
    elif cmd.command == "up":
        controller.set_velocity(vx=0, vy=0, vz=-speed*0.5, yaw=0)
        
    elif cmd.command == "down":
        controller.set_velocity(vx=0, vy=0, vz=speed*0.5, yaw=0)
        
    elif cmd.command == "yaw_left":
        controller.set_velocity(vx=0, vy=0, vz=0, yaw=-yaw_rate_rad)
        
    elif cmd.command == "yaw_right":
        controller.set_velocity(vx=0, vy=0, vz=0, yaw=yaw_rate_rad)
        
    elif cmd.command == "stop":
        controller.set_velocity(vx=0, vy=0, vz=0, yaw=0)
        
    else:
        raise HTTPException(status_code=400, detail=f"Unknown command: {cmd.command}")
    
    return {
        "status": "success",
        "command": cmd.command,
        "velocity": {
            "vx": controller.vx,
            "vy": controller.vy,
            "vz": controller.vz,
            "yaw": controller.yaw
        }
    }


# =====================================
# COMPLETE MAIN.PY WITH MANUAL CONTROL
# =====================================

"""
Add this to your main.py:

from fastapi import FastAPI
from manual_control_api import (
    init_controller,
    manual_arm,
    manual_disarm,
    manual_start,
    manual_stop,
    manual_command,
    ManualCommand
)

app = FastAPI()

# ... your existing endpoints ...

# Add manual control endpoints
app.post("/manual/arm")(manual_arm)
app.post("/manual/disarm")(manual_disarm)
app.post("/manual/start")(manual_start)
app.post("/manual/stop")(manual_stop)
app.post("/manual/command")(manual_command)
"""