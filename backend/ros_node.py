import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy

from px4_msgs.msg import (
    VehicleLocalPosition,
    VehicleStatus,
    VehicleAttitude
)
from sensor_msgs.msg import Image

import asyncio
import json
import websockets
import base64
from cv_bridge import CvBridge
import cv2
import threading
import math
from nav_msgs.msg import Path

# ===================== GLOBALS =====================
clients = set()
bridge = CvBridge()
loop = None

PX4_QOS = QoSProfile(
    depth=1,
    reliability=ReliabilityPolicy.BEST_EFFORT,
    durability=DurabilityPolicy.VOLATILE
)

# ===================== QUAT → EULER =====================
def euler_from_quaternion(x, y, z, w):
    """
    Convert quaternion (x, y, z, w) to roll, pitch, yaw (radians)
    """
    t0 = +2.0 * (w * x + y * z)
    t1 = +1.0 - 2.0 * (x * x + y * y)
    roll = math.atan2(t0, t1)

    t2 = +2.0 * (w * y - z * x)
    t2 = max(min(t2, 1.0), -1.0)
    pitch = math.asin(t2)

    t3 = +2.0 * (w * z + x * y)
    t4 = +1.0 - 2.0 * (y * y + z * z)
    yaw = math.atan2(t3, t4)

    return roll, pitch, yaw

# ===================== ROS NODE =====================
class Px4Listener(Node):
    def __init__(self):
        super().__init__('px4_listener', namespace='USER1/PX4_1')

        self.create_subscription(
            VehicleLocalPosition,
            'fmu/out/vehicle_local_position_v1',
            self.pose_cb,
            PX4_QOS
        )

        self.create_subscription(
            VehicleStatus,
            'fmu/out/vehicle_status_v1',
            self.status_cb,
            PX4_QOS
        )

        self.create_subscription(
            VehicleAttitude,
            'fmu/out/vehicle_attitude',
            self.attitude_cb,
            PX4_QOS
        )

        self.create_subscription(
            Image,
            '/world/lawn/model/x500_1/link/follow_cam_link/sensor/camera_sensor/image',
            self.image_cb,
            10
        )

        self.get_logger().info("✓ PX4 + Camera + Attitude subscriptions active")

    # ---------- POSITION ----------
    def pose_cb(self, msg):
        if loop and clients:
            asyncio.run_coroutine_threadsafe(
                broadcast({
                    "type": "pose",
                    "x": msg.x,
                    "y": msg.y,
                    "z": msg.z,
                    "vx": msg.vx,
                    "vy": msg.vy,
                    "vz": msg.vz
                }),
                loop
            )

    # ---------- STATUS ----------
    def status_cb(self, msg):
        if loop and clients:
            asyncio.run_coroutine_threadsafe(
                broadcast({
                    "type": "status",
                    "arming_state": msg.arming_state,
                    "nav_state": msg.nav_state,
                    "failsafe": msg.failsafe
                }),
                loop
            )

    # ---------- ATTITUDE (YAW LIVE) ----------
    def attitude_cb(self, msg):
        if not (loop and clients):
            return

        # PX4 quaternion format: q = [w, x, y, z]
        q = msg.q
        w, x, y, z = q[0], q[1], q[2], q[3]

        roll, pitch, yaw = euler_from_quaternion(x, y, z, w)

        asyncio.run_coroutine_threadsafe(
            broadcast({
                "type": "attitude",
                "roll": roll,
                "pitch": pitch,
                "yaw": yaw,
                "yaw_deg": math.degrees(yaw)
            }),
            loop
        )

    # ---------- CAMERA ----------
    def image_cb(self, msg):
        if loop and clients:
            try:
                img = bridge.imgmsg_to_cv2(msg, 'bgr8')
                img = cv2.resize(img, (640, 480))
                _, buf = cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, 80])

                asyncio.run_coroutine_threadsafe(
                    broadcast({
                        "type": "image",
                        "data": base64.b64encode(buf).decode()
                    }),
                    loop
                )
            except Exception as e:
                self.get_logger().error(f"Image error: {e}")

# ===================== WEBSOCKET =====================
async def broadcast(data):
    msg = json.dumps(data)
    dead = set()
    for ws in clients:
        try:
            await ws.send(msg)
        except:
            dead.add(ws)
    clients.difference_update(dead)

async def ws_server():
    async def handler(ws):
        clients.add(ws)
        print(f"[WS] Client connected ({len(clients)})")
        try:
            await ws.wait_closed()
        finally:
            clients.discard(ws)
            print(f"[WS] Client disconnected ({len(clients)})")

    print("[ROS_NODE] WebSocket → ws://0.0.0.0:9001")
    await websockets.serve(handler, "0.0.0.0", 9001)
    await asyncio.Future()

# ===================== MAIN =====================
def spin_ros(node):
    rclpy.spin(node)

def main():
    global loop
    print("🚀 Starting ROS node...")
    rclpy.init()

    node = Px4Listener()
    threading.Thread(target=spin_ros, args=(node,), daemon=True).start()

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.run_until_complete(ws_server())

if __name__ == "__main__":
    main()
