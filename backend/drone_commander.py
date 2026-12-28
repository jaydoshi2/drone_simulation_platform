#!/usr/bin/env python3

import asyncio
import threading
from typing import Optional, Dict, Any

import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy, HistoryPolicy

from px4_msgs.msg import (
    VehicleCommand,
    VehicleCommandAck,
    OffboardControlMode,
    TrajectorySetpoint,
)

# Match PX4 ROS2 example QoS for fmu topics (important!)
PX4_QOS = QoSProfile(
    reliability=ReliabilityPolicy.BEST_EFFORT,
    durability=DurabilityPolicy.TRANSIENT_LOCAL,
    history=HistoryPolicy.KEEP_LAST,
    depth=1,
)


class DroneCommander:
    """
    Long-lived ROS 2 node that publishes PX4 vehicle commands.
    Use as a singleton from FastAPI (see get_commander()).
    """

    def __init__(self, namespace: str = "USER1/PX4_1", system_id: int = 1, component_id: int = 1):
        if not rclpy.ok():
            rclpy.init()

        self.namespace = namespace
        self.system_id = system_id
        self.component_id = component_id

        self.node = Node("drone_commander", namespace=self.namespace)

        # Publishers (relative topics => /USER1/PX4_1/fmu/in/...)
        self.command_pub = self.node.create_publisher(VehicleCommand, "fmu/in/vehicle_command", PX4_QOS)
        self.offboard_pub = self.node.create_publisher(OffboardControlMode, "fmu/in/offboard_control_mode", PX4_QOS)
        self.trajectory_pub = self.node.create_publisher(TrajectorySetpoint, "fmu/in/trajectory_setpoint", PX4_QOS)

        # ACK subscription (relative topic => /USER1/PX4_1/fmu/out/vehicle_command_ack)
        self._last_ack: Optional[VehicleCommandAck] = None
        self._ack_event = threading.Event()
        self.ack_sub = self.node.create_subscription(
            VehicleCommandAck,
            "fmu/out/vehicle_command_ack",
            self._ack_cb,
            PX4_QOS,
        )

        # Spin in background (FastAPI stays async)
        self._spin_thread = threading.Thread(target=self._spin, daemon=True)
        self._spin_thread.start()

        self.node.get_logger().info("[COMMANDER] Drone commander initialized")

    def _spin(self):
        rclpy.spin(self.node)

    def _ack_cb(self, msg: VehicleCommandAck):
        self._last_ack = msg
        self._ack_event.set()

    def _timestamp_us(self) -> int:
        return int(self.node.get_clock().now().nanoseconds / 1000)

    def _make_vehicle_command(
        self,
        command: int,
        param1: float = 0.0,
        param2: float = 0.0,
        param3: float = 0.0,
        param4: float = 0.0,
        param5: float = 0.0,
        param6: float = 0.0,
        param7: float = 0.0,
    ) -> VehicleCommand:
        msg = VehicleCommand()
        msg.timestamp = self._timestamp_us()

        msg.command = int(command)
        msg.param1 = float(param1)
        msg.param2 = float(param2)
        msg.param3 = float(param3)
        msg.param4 = float(param4)
        msg.param5 = float(param5)
        msg.param6 = float(param6)
        msg.param7 = float(param7)

        msg.target_system = int(self.system_id)
        msg.target_component = int(self.component_id)
        msg.source_system = int(self.system_id)
        msg.source_component = int(self.component_id)
        msg.from_external = True
        return msg

    async def _send_and_wait_ack(self, msg: VehicleCommand, timeout_s: float = 1.0) -> Dict[str, Any]:
        self._ack_event.clear()
        self._last_ack = None

        self.command_pub.publish(msg)

        loop = asyncio.get_running_loop()
        got = await loop.run_in_executor(None, self._ack_event.wait, timeout_s)

        if not got or self._last_ack is None:
            return {
                "sent": True,
                "ack": False,
                "message": "Command published, but no VehicleCommandAck received (timeout).",
                "command": int(msg.command),
            }

        ack = self._last_ack
        return {
            "sent": True,
            "ack": True,
            "command": int(ack.command),
            "result": int(ack.result),
            "result_param1": int(ack.result_param1),
            "result_param2": int(ack.result_param2),
            "target_system": int(ack.target_system),
            "target_component": int(ack.target_component),
        }

    # -----------------------------
    # PX4 setpoint helpers
    # -----------------------------
    def publish_offboard_control_mode(self, velocity: bool = True, position: bool = False):
        msg = OffboardControlMode()
        msg.timestamp = self._timestamp_us()
        msg.position = bool(position)
        msg.velocity = bool(velocity)
        msg.acceleration = False
        msg.attitude = False
        msg.body_rate = False
        self.offboard_pub.publish(msg)

    def publish_trajectory_setpoint(self, vx=0.0, vy=0.0, vz=0.0, yawspeed=0.0):
        msg = TrajectorySetpoint()
        msg.timestamp = self._timestamp_us()

        msg.position = [float("nan"), float("nan"), float("nan")]
        msg.velocity = [float(vx), float(vy), float(vz)]
        msg.acceleration = [float("nan"), float("nan"), float("nan")]
        msg.yaw = float("nan")
        msg.yawspeed = float(yawspeed)

        self.trajectory_pub.publish(msg)

    async def set_offboard_mode(self) -> Dict[str, Any]:
        # Prime PX4 with setpoints
        for _ in range(10):
            self.publish_offboard_control_mode(velocity=True, position=False)
            self.publish_trajectory_setpoint(0.0, 0.0, 0.0, 0.0)
            await asyncio.sleep(0.05)

        msg = self._make_vehicle_command(
            VehicleCommand.VEHICLE_CMD_DO_SET_MODE,
            param1=1.0,  # MAV_MODE_FLAG_CUSTOM_MODE_ENABLED
            param2=6.0,  # PX4_CUSTOM_MAIN_MODE_OFFBOARD
        )
        return await self._send_and_wait_ack(msg, timeout_s=1.5)

    # -----------------------------
    # Public API
    # -----------------------------
    async def arm(self) -> Dict[str, Any]:
        msg = self._make_vehicle_command(
            VehicleCommand.VEHICLE_CMD_COMPONENT_ARM_DISARM,
            param1=1.0,
        )
        return await self._send_and_wait_ack(msg, timeout_s=1.5)

    async def disarm(self) -> Dict[str, Any]:
        msg = self._make_vehicle_command(
            VehicleCommand.VEHICLE_CMD_COMPONENT_ARM_DISARM,
            param1=0.0,
        )
        return await self._send_and_wait_ack(msg, timeout_s=1.5)

    async def takeoff(self, altitude: float = 2.0) -> Dict[str, Any]:
        msg = self._make_vehicle_command(
            VehicleCommand.VEHICLE_CMD_NAV_TAKEOFF,
            param7=float(altitude),
        )
        return await self._send_and_wait_ack(msg, timeout_s=2.0)

    async def land(self) -> Dict[str, Any]:
        msg = self._make_vehicle_command(VehicleCommand.VEHICLE_CMD_NAV_LAND)
        return await self._send_and_wait_ack(msg, timeout_s=2.0)

    async def return_to_launch(self) -> Dict[str, Any]:
        msg = self._make_vehicle_command(VehicleCommand.VEHICLE_CMD_NAV_RETURN_TO_LAUNCH)
        return await self._send_and_wait_ack(msg, timeout_s=2.0)

    async def move(self, direction: str, speed: float = 0.5) -> Dict[str, Any]:
        offboard_result = await self.set_offboard_mode()

        vx, vy, vz = 0.0, 0.0, 0.0
        # NED: +x forward, +y right, +z down
        if direction == "forward":
            vx = float(speed)
        elif direction == "backward":
            vx = -float(speed)
        elif direction == "right":
            vy = float(speed)
        elif direction == "left":
            vy = -float(speed)
        elif direction == "down":
            vz = float(speed)
        elif direction == "up":
            vz = -float(speed)

        for _ in range(10):
            self.publish_offboard_control_mode(velocity=True, position=False)
            self.publish_trajectory_setpoint(vx, vy, vz, 0.0)
            await asyncio.sleep(0.05)

        return {"offboard": offboard_result, "message": f"Moving {direction} at {speed} m/s"}

    async def yaw(self, direction: str, rate: float = 30.0) -> Dict[str, Any]:
        offboard_result = await self.set_offboard_mode()

        yawspeed = float(rate) * 0.01745329252  # deg/s -> rad/s
        if direction == "left":
            yawspeed = -yawspeed

        for _ in range(10):
            self.publish_offboard_control_mode(velocity=True, position=False)
            self.publish_trajectory_setpoint(0.0, 0.0, 0.0, yawspeed)
            await asyncio.sleep(0.05)

        return {"offboard": offboard_result, "message": f"Yawing {direction} at {rate} deg/s"}

    async def stop(self) -> Dict[str, Any]:
        offboard_result = await self.set_offboard_mode()

        for _ in range(10):
            self.publish_offboard_control_mode(velocity=True, position=False)
            self.publish_trajectory_setpoint(0.0, 0.0, 0.0, 0.0)
            await asyncio.sleep(0.05)

        return {"offboard": offboard_result, "message": "Stop command sent"}

    def shutdown(self):
        if hasattr(self, "node") and self.node is not None:
            self.node.destroy_node()


# Singleton accessor used by your FastAPI main.py
_commander: Optional[DroneCommander] = None
_commander_lock = threading.Lock()


def get_commander() -> DroneCommander:
    global _commander
    with _commander_lock:
        if _commander is None:
            _commander = DroneCommander(namespace="USER1/PX4_1", system_id=1, component_id=1)
        return _commander
