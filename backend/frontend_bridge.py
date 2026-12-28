#!/usr/bin/env python3
import rclpy
from rclpy.node import Node
from geometry_msgs.msg import Twist
from std_msgs.msg import Bool
from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy, HistoryPolicy
import threading

# QoS profile for PX4
PX4_QOS = QoSProfile(
    reliability=ReliabilityPolicy.BEST_EFFORT,
    durability=DurabilityPolicy.VOLATILE,
    history=HistoryPolicy.KEEP_LAST,
    depth=1,
)


class FrontendBridge(Node):
    """
    ROS2 node that bridges FastAPI commands to PX4 via ROS2 topics.
    Publishes to:
      - /USER1/PX4_1/offboard_velocity_cmd (Twist) - velocity commands
      - /USER1/PX4_1/arm_message (Bool) - arm/disarm commands
    """
    
    def __init__(self):
        super().__init__('frontend_bridge', namespace='USER1/PX4_1')
        
        # Publishers
        self.vel_pub = self.create_publisher(
            Twist,
            'offboard_velocity_cmd',
            PX4_QOS
        )
        
        self.arm_pub = self.create_publisher(
            Bool,
            'arm_message',
            PX4_QOS
        )
        
        self.get_logger().info("✓ Frontend Bridge initialized")
    
    def set_arm(self, arm: bool):
        """Publish arm/disarm command"""
        try:
            msg = Bool()
            msg.data = arm
            self.arm_pub.publish(msg)
            self.get_logger().info(f"{'ARM' if arm else 'DISARM'} command sent")
        except Exception as e:
            self.get_logger().error(f"Failed to send arm command: {e}")
    
    def set_velocity(self, vx: float, vy: float, vz: float, yawspeed: float):
        """
        Publish velocity command in NED frame
        vx: North (forward/backward)
        vy: East (right/left)  
        vz: Down (up/down)
        yawspeed: Yaw rate in rad/s
        """
        msg = Twist()
        msg.linear.x = vx
        msg.linear.y = vy
        msg.linear.z = vz
        msg.angular.z = yawspeed
        self.vel_pub.publish(msg)
        self.get_logger().info(f"Velocity command: vx={vx:.2f}, vy={vy:.2f}, vz={vz:.2f}, yaw={yawspeed:.2f}")
    
    def stop(self):
        """Send zero velocity command"""
        self.set_velocity(0.0, 0.0, 0.0, 0.0)
        self.get_logger().info("STOP command sent")


# Global bridge instance
_bridge = None
_ros_thread = None
_rclpy_initialized = False


def init_bridge():
    """Initialize ROS2 and create the bridge node"""
    global _bridge, _ros_thread, _rclpy_initialized
    
    if _bridge is not None:
        return _bridge
    
    # Initialize rclpy if not already done
    if not _rclpy_initialized:
        rclpy.init()
        _rclpy_initialized = True
    
    # Create bridge node
    _bridge = FrontendBridge()
    
    # Spin in a separate thread
    def spin_bridge():
        rclpy.spin(_bridge)
    
    _ros_thread = threading.Thread(target=spin_bridge, daemon=True)
    _ros_thread.start()
    
    print("✓ Frontend Bridge ROS2 node started")
    return _bridge


def get_bridge():
    """Get the global bridge instance, creating it if necessary"""
    global _bridge
    
    if _bridge is None:
        return init_bridge()
    
    return _bridge


def shutdown_bridge():
    """Cleanup ROS2 resources"""
    global _bridge, _rclpy_initialized
    
    if _bridge is not None:
        _bridge.destroy_node()
        _bridge = None
    
    if _rclpy_initialized:
        rclpy.shutdown()
        _rclpy_initialized = False