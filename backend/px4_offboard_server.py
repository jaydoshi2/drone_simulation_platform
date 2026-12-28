# #!/usr/bin/env python3
# import rclpy
# from rclpy.node import Node
# from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy, HistoryPolicy
# import math
# from px4_msgs.msg import OffboardControlMode, TrajectorySetpoint, VehicleStatus, VehicleCommand,VehicleAttitude
# from geometry_msgs.msg import Twist
# from std_msgs.msg import Bool


# from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy, HistoryPolicy
# from rclpy.qos import qos_profile_sensor_data

# PX4_IN_QOS = QoSProfile(
#     reliability=ReliabilityPolicy.BEST_EFFORT,
#     durability=DurabilityPolicy.TRANSIENT_LOCAL,
#     history=HistoryPolicy.KEEP_LAST,
#     depth=1,
# )

# PX4_OUT_QOS = qos_profile_sensor_data  # BEST_EFFORT + VOLATILE


# class Px4OffboardServer(Node):
#     """
#     - Subscribes:
#         /USER1/PX4_1/offboard_velocity_cmd   (Twist)  -> desired NED velocity + yaw rate
#         /USER1/PX4_1/arm_message             (Bool)   -> True requests (offboard + arm), False requests disarm
#         /USER1/PX4_1/fmu/out/vehicle_status_v1 (VehicleStatus)
#     - Publishes to PX4:
#         /USER1/PX4_1/fmu/in/offboard_control_mode
#         /USER1/PX4_1/fmu/in/trajectory_setpoint
#         /USER1/PX4_1/fmu/in/vehicle_command
#     """

#     def __init__(self):
#         super().__init__("px4_offboard_server", namespace="USER1/PX4_1")

#         # PX4 status
#         self.nav_state = VehicleStatus.NAVIGATION_STATE_MAX
#         self.arming_state = VehicleStatus.ARMING_STATE_DISARMED
#         self.preflight_ok = False
#         self.failsafe = False

#         # Desired command (NED velocities, yawspeed in rad/s)
#         self.cmd_vx = 0.0
#         self.cmd_vy = 0.0
#         self.cmd_vz = 0.0
#         self.cmd_yawspeed = 0.0

#         # FSM / arming request
#         self.arm_request = False
#         self.offboard_enabled = False
#         self.setpoint_counter = 0  # used to stream setpoints before arming/offboard

#         # Subs
#         self.create_subscription(VehicleStatus, "fmu/out/vehicle_status_v1", self.status_cb, PX4_OUT_QOS)
#         self.create_subscription(Twist, "offboard_velocity_cmd", self.cmd_cb, PX4_OUT_QOS)
#         self.create_subscription(Bool, "arm_message", self.arm_cb, PX4_OUT_QOS)
#         self.create_subscription(VehicleAttitude,"fmu/out/vehicle_attitude",self.attitude_cb,PX4_OUT_QOS)

#         # Pubs
#         self.pub_offboard = self.create_publisher(OffboardControlMode, "fmu/in/offboard_control_mode", PX4_IN_QOS)
#         self.pub_traj = self.create_publisher(TrajectorySetpoint, "fmu/in/trajectory_setpoint", PX4_IN_QOS)
#         self.pub_cmd = self.create_publisher(VehicleCommand, "fmu/in/vehicle_command", PX4_IN_QOS)


#         # Timers:
#         # - 20Hz stream setpoints + OffboardControlMode (safe >2Hz requirement)
#         # - 10Hz state machine
#         self.create_timer(0.05, self.stream_loop)   # 20 Hz
#         self.create_timer(0.1, self.state_loop)     # 10 Hz

#         self.get_logger().info("✓ PX4 Offboard Server ready")

#     def now_us(self) -> int:
#         return int(self.get_clock().now().nanoseconds / 1000)

#     def publish_vehicle_command(self, command, param1=0.0, param2=0.0, param7=0.0):
#         msg = VehicleCommand()
#         msg.timestamp = self.now_us()
#         msg.command = int(command)
#         msg.param1 = float(param1)
#         msg.param2 = float(param2)
#         msg.param7 = float(param7)
#         msg.target_system = 1
#         msg.target_component = 1
#         msg.source_system = 1
#         msg.source_component = 1
#         msg.from_external = True
#         self.pub_cmd.publish(msg)

#     def status_cb(self, msg: VehicleStatus):
#         self.nav_state = msg.nav_state
#         self.arming_state = msg.arming_state
#         self.preflight_ok = msg.pre_flight_checks_pass
#         self.failsafe = msg.failsafe

#     def cmd_cb(self, msg: Twist):
#         # Treat incoming command as NED velocities (world frame):
#         # +x forward, +y right, +z down. Yawspeed in rad/s.
#         self.cmd_vx = float(msg.linear.x)
#         self.cmd_vy = float(msg.linear.y)
#         self.cmd_vz = float(msg.linear.z)
#         self.cmd_yawspeed = float(msg.angular.z)

#     def arm_cb(self, msg: Bool):
#         self.arm_request = bool(msg.data)


#     def attitude_cb(self, msg: VehicleAttitude):
#         qw, qx, qy, qz = msg.q

#         # PX4 quaternion → yaw (NED)
#         yaw_ned = math.atan2(
#             2.0 * (qw * qz + qx * qy),
#             1.0 - 2.0 * (qy * qy + qz * qz)
#         )

#         self.yaw_ned = yaw_ned
#         self.yaw_enu = -yaw_ned   # convert to ENU

#     def stream_loop(self):
#         # Always stream setpoints when offboard is enabled OR when arming is requested.
#         # PX4 requires continuous streaming (>= ~2Hz) and usually for ~1s before allowing offboard arm/switch. [web:62][web:3]
#         if not (self.arm_request or self.offboard_enabled):
#             return

#         ts = self.now_us()

#         off = OffboardControlMode()
#         off.timestamp = ts
#         off.position = False
#         off.velocity = True
#         off.acceleration = False
#         off.attitude = False
#         off.body_rate = False
#         self.pub_offboard.publish(off)

#         sp = TrajectorySetpoint()
#         sp.timestamp = ts
#         sp.position = [float("nan"), float("nan"), float("nan")]
#         sp.velocity = [self.cmd_vx, self.cmd_vy, self.cmd_vz]
#         sp.acceleration = [float("nan"), float("nan"), float("nan")]
#         sp.yaw = float("nan")
#         sp.yawspeed = self.cmd_yawspeed
#         self.pub_traj.publish(sp)

#         self.setpoint_counter += 1

#     def state_loop(self):
#         # If frontend requests DISARM:
#         if not self.arm_request:
#             self.offboard_enabled = False
#             self.setpoint_counter = 0
#             if self.arming_state == VehicleStatus.ARMING_STATE_ARMED:
#                 self.publish_vehicle_command(VehicleCommand.VEHICLE_CMD_COMPONENT_ARM_DISARM, param1=0.0)
#             return

#         # Frontend requests ARM:
#         if not self.preflight_ok or self.failsafe:
#             # Don’t try to arm if PX4 says preflight failed
#             return

#         # Ensure we've streamed setpoints for about 1 second at 20Hz before switching/arming. [web:62][web:3]
#         if self.setpoint_counter < 20:
#             return

#         # Switch to OFFBOARD
#         self.publish_vehicle_command(VehicleCommand.VEHICLE_CMD_DO_SET_MODE, param1=1.0, param2=6.0)
#         self.offboard_enabled = True

#         # Arm
#         if self.arming_state != VehicleStatus.ARMING_STATE_ARMED:
#             self.publish_vehicle_command(VehicleCommand.VEHICLE_CMD_COMPONENT_ARM_DISARM, param1=1.0)


# def main():
#     rclpy.init()
#     node = Px4OffboardServer()
#     rclpy.spin(node)
#     node.destroy_node()
#     rclpy.shutdown()


# if __name__ == "__main__":
#     main()


#!/usr/bin/env python3
import rclpy
import math
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy, HistoryPolicy
from rclpy.qos import qos_profile_sensor_data

from px4_msgs.msg import (
    OffboardControlMode,
    TrajectorySetpoint,
    VehicleStatus,
    VehicleCommand,
    VehicleAttitude
)
from geometry_msgs.msg import Twist
from std_msgs.msg import Bool


PX4_IN_QOS = QoSProfile(
    reliability=ReliabilityPolicy.BEST_EFFORT,
    durability=DurabilityPolicy.TRANSIENT_LOCAL,
    history=HistoryPolicy.KEEP_LAST,
    depth=1,
)

PX4_OUT_QOS = qos_profile_sensor_data


class Px4OffboardServer(Node):

    def __init__(self):
        super().__init__("px4_offboard_server", namespace="USER1/PX4_1")

        # PX4 state
        self.nav_state = VehicleStatus.NAVIGATION_STATE_MAX
        self.arming_state = VehicleStatus.ARMING_STATE_DISARMED
        self.preflight_ok = False
        self.failsafe = False

        # Commanded velocities (NED)
        self.cmd_vx = 0.0
        self.cmd_vy = 0.0
        self.cmd_vz = 0.0
        self.cmd_yawspeed = 0.0

        # Current attitude
        self.yaw_ned = 0.0
        self.yaw_enu = 0.0

        # FSM
        self.arm_request = False
        self.offboard_enabled = False
        self.setpoint_counter = 0

        # Subscribers
        self.create_subscription(
            VehicleStatus,
            "fmu/out/vehicle_status_v1",
            self.status_cb,
            PX4_OUT_QOS
        )

        self.create_subscription(
            Twist,
            "offboard_velocity_cmd",
            self.cmd_cb,
            PX4_OUT_QOS
        )

        self.create_subscription(
            Bool,
            "arm_message",
            self.arm_cb,
            PX4_OUT_QOS
        )

        self.create_subscription(
            VehicleAttitude,
            "fmu/out/vehicle_attitude",
            self.attitude_cb,
            PX4_OUT_QOS
        )

        # Publishers
        self.pub_offboard = self.create_publisher(
            OffboardControlMode,
            "fmu/in/offboard_control_mode",
            PX4_IN_QOS
        )

        self.pub_traj = self.create_publisher(
            TrajectorySetpoint,
            "fmu/in/trajectory_setpoint",
            PX4_IN_QOS
        )

        self.pub_cmd = self.create_publisher(
            VehicleCommand,
            "fmu/in/vehicle_command",
            PX4_IN_QOS
        )

        # Timers
        self.create_timer(0.05, self.stream_loop)   # 20 Hz
        self.create_timer(0.1, self.state_loop)     # 10 Hz

        self.get_logger().info("✓ PX4 Offboard Server with Yaw enabled")

    def now_us(self):
        return int(self.get_clock().now().nanoseconds / 1000)

    def publish_vehicle_command(self, command, param1=0.0, param2=0.0):
        msg = VehicleCommand()
        msg.timestamp = self.now_us()
        msg.command = int(command)
        msg.param1 = float(param1)
        msg.param2 = float(param2)
        msg.target_system = 1
        msg.target_component = 1
        msg.source_system = 1
        msg.source_component = 1
        msg.from_external = True
        self.pub_cmd.publish(msg)

    def status_cb(self, msg: VehicleStatus):
        self.nav_state = msg.nav_state
        self.arming_state = msg.arming_state
        self.preflight_ok = msg.pre_flight_checks_pass
        self.failsafe = msg.failsafe

    def cmd_cb(self, msg: Twist):
        self.cmd_vx = msg.linear.x
        self.cmd_vy = msg.linear.y
        self.cmd_vz = msg.linear.z
        self.cmd_yawspeed = msg.angular.z

    def arm_cb(self, msg: Bool):
        self.arm_request = bool(msg.data)

    def attitude_cb(self, msg: VehicleAttitude):
        qw, qx, qy, qz = msg.q

        # PX4 quaternion → yaw (NED)
        yaw_ned = math.atan2(
            2.0 * (qw * qz + qx * qy),
            1.0 - 2.0 * (qy * qy + qz * qz)
        )

        self.yaw_ned = yaw_ned
        self.yaw_enu = -yaw_ned   # convert to ENU

    def stream_loop(self):
        if not (self.arm_request or self.offboard_enabled):
            return

        ts = self.now_us()

        off = OffboardControlMode()
        off.timestamp = ts
        off.position = False
        off.velocity = True
        off.acceleration = False
        off.attitude = False
        off.body_rate = False
        self.pub_offboard.publish(off)

        sp = TrajectorySetpoint()
        sp.timestamp = ts
        sp.velocity = [self.cmd_vx, self.cmd_vy, self.cmd_vz]
        sp.yaw = float("nan")
        sp.yawspeed = self.cmd_yawspeed
        self.pub_traj.publish(sp)

        self.setpoint_counter += 1

    def state_loop(self):
        if not self.arm_request:
            self.offboard_enabled = False
            self.setpoint_counter = 0
            if self.arming_state == VehicleStatus.ARMING_STATE_ARMED:
                self.publish_vehicle_command(
                    VehicleCommand.VEHICLE_CMD_COMPONENT_ARM_DISARM,
                    param1=0.0
                )
            return

        if not self.preflight_ok or self.failsafe:
            return

        if self.setpoint_counter < 20:
            return

        self.publish_vehicle_command(
            VehicleCommand.VEHICLE_CMD_DO_SET_MODE,
            param1=1.0,
            param2=6.0
        )

        self.offboard_enabled = True

        if self.arming_state != VehicleStatus.ARMING_STATE_ARMED:
            self.publish_vehicle_command(
                VehicleCommand.VEHICLE_CMD_COMPONENT_ARM_DISARM,
                param1=1.0
            )


def main():
    rclpy.init()
    node = Px4OffboardServer()
    rclpy.spin(node)
    node.destroy_node()
    rclpy.shutdown()


if __name__ == "__main__":
    main()
