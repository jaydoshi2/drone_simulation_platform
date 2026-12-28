import subprocess
import os
import signal
import sys
import threading
import time
import asyncio
from concurrent.futures import ThreadPoolExecutor

processes = []
simulation_status = {
    "running": False,
    "stage": "idle",
    "progress": 0
}

HOME = os.environ.get("HOME", "~")
executor = ThreadPoolExecutor(max_workers=1)

def get_simulation_status():
    return simulation_status.copy()


def stream_logs(name, process, started_keywords=None, progress_callback=None, stage_name="", progress_value=0, loop=None):
    """Stream logs and detect startup completion"""
    started = False

    def reader(pipe):
        nonlocal started
        for line in iter(pipe.readline, b''):
            text = line.decode(errors="ignore").rstrip()
            
            # Only print important messages
            if started_keywords and any(kw in text for kw in started_keywords):
                print(f"[{name}] {text}")
            
            if started_keywords and not started:
                for kw in started_keywords:
                    if kw in text:
                        started = True
                        print(f"✓ {stage_name}")
                        if progress_callback and loop:
                            # Schedule the coroutine in the main event loop
                            asyncio.run_coroutine_threadsafe(
                                progress_callback(stage_name, progress_value, f"{name} started successfully"),
                                loop
                            )

    if process.stdout:
        threading.Thread(target=reader, args=(process.stdout,), daemon=True).start()
    if process.stderr:
        threading.Thread(target=reader, args=(process.stderr,), daemon=True).start()

    return lambda: started


async def start_simulation(progress_callback):
    global processes, simulation_status
    
    if processes:
        print("[SYSTEM] Simulation already running")
        await progress_callback("Error", 0, "Simulation already running")
        return

    simulation_status["running"] = True
    simulation_status["stage"] = "starting"
    simulation_status["progress"] = 0
    
    # Get the current event loop
    loop = asyncio.get_event_loop()

    try:
        # ---- GAZEBO (0-20%) ----
        await progress_callback("Gazebo", 5, "Starting Gazebo simulator...")
        print("\n🚀 STARTING GAZEBO")
        
        gazebo_cmd = f"""
        source {HOME}/PX4/PX4-Autopilot/build/px4_sitl_default/rootfs/gz_env.sh
        python3 {HOME}/PX4/PX4-Autopilot/Tools/simulation/gz/simulation-gazebo \
        --world lawn --headless --gz_partition user1_px4_1
        """

        gazebo = subprocess.Popen(
            ["bash", "-c", gazebo_cmd],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            preexec_fn=os.setsid
        )

        stream_logs("GAZEBO", gazebo, ["Running", "Loaded"], progress_callback, "Gazebo", 20, loop)
        processes.append(gazebo)
        await asyncio.sleep(5)

        # ---- PX4 (20-40%) ----
        await progress_callback("PX4", 25, "Starting PX4 autopilot...")
        print("\n🚀 STARTING PX4")
        
        px4_cmd = f"""
        export PX4_GZ_STANDALONE=1
        export PX4_GZ_WORLD=lawn
        export GZ_PARTITION=user1_px4_1
        export PX4_UXRCE_DDS_NS=USER1/PX4_1
        export PX4_UXRCE_DDS_PORT=8888
        export MAV_SYS_ID=1
        export PX4_SYS_AUTOSTART=4001
        export PX4_INSTANCE=1
        export PX4_GZ_MODEL_POSE="0,0,0,0,0,0"

        {HOME}/PX4/PX4-Autopilot/build/px4_sitl_default/bin/px4 -i 1
        """

        px4 = subprocess.Popen(
            ["bash", "-c", px4_cmd],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            preexec_fn=os.setsid
        )

        stream_logs("PX4", px4, ["Startup script returned successfully"], progress_callback, "PX4", 40, loop)
        processes.append(px4)
        await asyncio.sleep(2)

        # ---- MICRO XRCE AGENT (40-50%) ----
        await progress_callback("MicroXRCE", 42, "Starting MicroXRCE DDS Agent...")
        print("\n🚀 STARTING MicroXRCEAgent")
        
        agent = subprocess.Popen(
            ["MicroXRCEAgent", "udp4", "-p", "8888"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            preexec_fn=os.setsid
        )

        stream_logs("XRCE", agent, ["Client connected"], progress_callback, "MicroXRCE", 50, loop)
        processes.append(agent)
        await asyncio.sleep(1)

        # ---- CAMERA BRIDGE (50-60%) ----
        await progress_callback("Camera Bridge", 52, "Starting camera bridge...")
        print("\n🚀 STARTING CAMERA BRIDGE")
        
        bridge_cmd = """
        export GZ_PARTITION=user1_px4_1
        ros2 run ros_gz_bridge parameter_bridge \
        /world/lawn/model/x500_1/link/follow_cam_link/sensor/camera_sensor/image@sensor_msgs/msg/Image@gz.msgs.Image
        """

        bridge = subprocess.Popen(
            ["bash", "-c", bridge_cmd],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            preexec_fn=os.setsid
        )

        stream_logs("BRIDGE", bridge, ["Created"], progress_callback, "Camera Bridge", 60, loop)
        processes.append(bridge)
        await asyncio.sleep(1)

        # ---- ROS TELEMETRY NODE (60-75%) ----
        await progress_callback("Telemetry Node", 65, "Starting telemetry server...")
        print("\n🚀 STARTING ROS TELEMETRY NODE")
        
        ros_node_path = f"{HOME}/Desktop/drone_simulation_platform/backend/ros_node.py"
        ros_cmd = f"""
        source /opt/ros/humble/setup.bash
        source {HOME}/ros2_ws/install/setup.bash
        export GZ_PARTITION=user1_px4_1
        python3 {ros_node_path}
        """

        ros_node = subprocess.Popen(
            ["bash", "-c", ros_cmd],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            preexec_fn=os.setsid
        )
        
        stream_logs("ROS_NODE", ros_node, ["WebSocket server started", "Node started"], progress_callback, "Telemetry Node", 75, loop)
        processes.append(ros_node)
        await asyncio.sleep(2)

        # ---- UNIFIED CONTROL SERVER (75-90%) ---- ✅ CHANGED
        await progress_callback("Unified Control", 80, "Starting unified control server...")
        print("\n🚀 STARTING UNIFIED CONTROL SERVER")
        
        # Path to the unified control server
        unified_server_path = f"{HOME}/Desktop/drone_simulation_platform/backend/unified_control_server.py"
        
        unified_cmd = f"""
        source /opt/ros/humble/setup.bash
        source {HOME}/ros2_ws/install/setup.bash
        python3 {unified_server_path}
        """
        
        unified_proc = subprocess.Popen(
            ["bash", "-c", unified_cmd],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            preexec_fn=os.setsid
        )
        
        stream_logs("UNIFIED_CTRL", unified_proc, ["WebSocket server listening", "MAVSDK: connected"], progress_callback, "Unified Control", 90, loop)
        processes.append(unified_proc)
        await asyncio.sleep(2)

        # ---- FINALIZATION (90-100%) ----
        await progress_callback("Finalizing", 95, "Initializing systems...")
        print("\n🔧 FINALIZING SETUP")
        await asyncio.sleep(1)

        await progress_callback("Complete", 100, "✓ All systems operational")
        print("\n✓ ALL SYSTEMS OPERATIONAL")
        print("\n" + "="*60)
        print("UNIFIED CONTROL SERVER READY")
        print("  • Manual control: ws://localhost:8765")
        print("  • PID control: Managed automatically")
        print("  • Switch modes via frontend or API")
        print("="*60 + "\n")
        
        simulation_status["stage"] = "running"
        simulation_status["progress"] = 100

    except Exception as e:
        print(f"❌ ERROR: {e}")
        await progress_callback("Error", simulation_status["progress"], f"Error: {str(e)}")
        stop_simulation()


def stop_simulation():
    global processes, simulation_status
    print("\n🛑 STOPPING SIMULATION")

    for p in processes:
        print(f"→ Stopping process {p}...")
        try:
            os.killpg(os.getpgid(p.pid), signal.SIGTERM)
            print(f"✓ Killed process group {p.pid}")
        except Exception as e:
            print(f"⚠ Could not kill process {p.pid}: {e}")

    processes = []
    simulation_status = {"running": False, "stage": "idle", "progress": 0}
    print("✓ SIMULATION STOPPED\n")