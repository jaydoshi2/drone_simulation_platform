from pymavlink import mavutil
import asyncio
import time

class DroneCommander:
    def __init__(self):
        self.connection = mavutil.mavlink_connection('udp:127.0.0.1:14540')
        self.connection.wait_heartbeat()
        print("[COMMANDER] Connected to PX4 via MAVLink")
    
    async def arm(self):
        self.connection.mav.command_long_send(
            self.connection.target_system,
            self.connection.target_component,
            mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM,
            0, 1, 0, 0, 0, 0, 0, 0
        )
        return {"message": "Armed"}
    
    async def disarm(self):
        self.connection.mav.command_long_send(
            self.connection.target_system,
            self.connection.target_component,
            mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM,
            0, 0, 0, 0, 0, 0, 0, 0
        )
        return {"message": "Disarmed"}
    
    async def takeoff(self, altitude=2.0):
        self.connection.mav.command_long_send(
            self.connection.target_system,
            self.connection.target_component,
            mavutil.mavlink.MAV_CMD_NAV_TAKEOFF,
            0, 0, 0, 0, 0, 0, 0, altitude
        )
        return {"message": f"Takeoff to {altitude}m"}
    
    async def land(self):
        self.connection.mav.command_long_send(
            self.connection.target_system,
            self.connection.target_component,
            mavutil.mavlink.MAV_CMD_NAV_LAND,
            0, 0, 0, 0, 0, 0, 0, 0
        )
        return {"message": "Landing"}
    
    async def return_to_launch(self):
        self.connection.mav.command_long_send(
            self.connection.target_system,
            self.connection.target_component,
            mavutil.mavlink.MAV_CMD_NAV_RETURN_TO_LAUNCH,
            0, 0, 0, 0, 0, 0, 0, 0
        )
        return {"message": "RTL"}
    
    async def move(self, direction, speed=0.5):
        # Implement using SET_POSITION_TARGET_LOCAL_NED
        vx, vy, vz = 0, 0, 0
        if direction == 'forward': vx = speed
        elif direction == 'backward': vx = -speed
        elif direction == 'left': vy = speed
        elif direction == 'right': vy = -speed
        elif direction == 'up': vz = -speed
        elif direction == 'down': vz = speed
        
        self.connection.mav.set_position_target_local_ned_send(
            0, 1, 1, mavutil.mavlink.MAV_FRAME_LOCAL_NED,
            0b0000111111000111, 0, 0, 0, vx, vy, vz, 0, 0, 0, 0, 0
        )
        return {"message": f"Moving {direction}"}
    
    async def yaw(self, direction, rate=30.0):
        yaw_rate = rate if direction == 'right' else -rate
        self.connection.mav.set_position_target_local_ned_send(
            0, 1, 1, mavutil.mavlink.MAV_FRAME_LOCAL_NED,
            0b0000111111111000, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, yaw_rate
        )
        return {"message": f"Yawing {direction}"}
    
    async def stop(self):
        self.connection.mav.set_position_target_local_ned_send(
            0, 1, 1, mavutil.mavlink.MAV_FRAME_LOCAL_NED,
            0b0000111111000111, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0
        )
        return {"message": "Stopped"}