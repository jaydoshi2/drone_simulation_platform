import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image
from cv_bridge import CvBridge
from flask import Flask, Response
import cv2

app = Flask(__name__)
bridge = CvBridge()
frame = None


class Cam(Node):
    def __init__(self):
        super().__init__('cam')
        self.create_subscription(
            Image,
            '/world/lawn/model/x500_1/link/follow_cam_link/sensor/camera_sensor/image',
            self.cb,
            10)

    def cb(self, msg):
        global frame
        try:
            frame = bridge.imgmsg_to_cv2(msg, 'bgr8')
        except Exception:
            frame = None


def gen():
    global frame
    while True:
        if frame is not None:
            _, jpg = cv2.imencode('.jpg', frame)
            yield (b'--frame\r\n'
                   b'Content-Type: image/jpeg\r\n\r\n' + jpg.tobytes() + b'\r\n')
        else:
            # send tiny sleep to avoid pegging CPU
            import time
            time.sleep(0.05)


@app.route('/video')
def video():
    return Response(gen(), mimetype='multipart/x-mixed-replace; boundary=frame')


def main():
    rclpy.init()
    Cam()
    app.run(host='0.0.0.0', port=8080, threaded=True)


if __name__ == '__main__':
    main()
