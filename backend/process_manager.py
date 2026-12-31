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

# ---------------------------------------------------------------------------
# Paths / identity – overridable via env so the same code runs on the host
# and inside a per-user session container (see docker/session/Dockerfile).
# ---------------------------------------------------------------------------
BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
PX4_DIR = os.environ.get("PX4_DIR", f"{HOME}/PX4/PX4-Autopilot")
PX4_BUILD_DIR = os.environ.get("PX4_BUILD_DIR", f"{PX4_DIR}/build/px4_sitl_default")
PX4_GZ_LAUNCHER = os.environ.get("PX4_GZ_LAUNCHER", f"{PX4_DIR}/Tools/simulation/gz/simulation-gazebo")
GZ_MODEL_STORE = os.environ.get("GZ_MODEL_STORE", f"{HOME}/.simulation-gazebo")
ROS_SETUP = os.environ.get("ROS_SETUP", "/opt/ros/humble/setup.bash")
ROS_WS_SETUP = os.environ.get("ROS_WS_SETUP", f"{HOME}/ros2_ws/install/setup.bash")
GZ_PARTITION = os.environ.get("GZ_PARTITION", "user1_px4_1")
SIM_WORLD = os.environ.get("SIM_WORLD", "lawn")
VERBOSE_LOGS = os.environ.get("SIM_VERBOSE_LOGS", "1") != "0"
# With ROS_LOCALHOST_ONLY=1 the ROS nodes only talk over loopback, so the XRCE agent's
# DDS participant must be localhost-only too (PX4 UXRCE_DDS_PTCFG=1), otherwise the
# /fmu/out/* publishers are never discovered and telemetry stays empty.
UXRCE_PTCFG = "1" if os.environ.get("ROS_LOCALHOST_ONLY") == "1" else "0"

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

            # SIM_VERBOSE_LOGS=1 (default): forward every line so `docker logs` shows
            # PX4 / XRCE / ROS / MAVSDK output. Set to 0 to print startup markers only.
            if text and (VERBOSE_LOGS or (started_keywords and any(kw in text for kw in started_keywords))):
                print(f"[{name}] {text}", flush=True)
            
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
        source {PX4_BUILD_DIR}/rootfs/gz_env.sh
        python3 {PX4_GZ_LAUNCHER} \
        --world {SIM_WORLD} --headless --gz_partition {GZ_PARTITION} --model_store {GZ_MODEL_STORE}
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
        export PX4_GZ_WORLD={SIM_WORLD}
        export GZ_PARTITION={GZ_PARTITION}
        export PX4_UXRCE_DDS_NS=USER1/PX4_1
        export PX4_UXRCE_DDS_PORT=8888
        export PX4_PARAM_UXRCE_DDS_PTCFG={UXRCE_PTCFG}
        export MAV_SYS_ID=1
        export PX4_SYS_AUTOSTART=4001
        export PX4_INSTANCE=1
        export PX4_GZ_MODEL_POSE="0,0,0,0,0,0"

        cd {PX4_BUILD_DIR}/rootfs
        {PX4_BUILD_DIR}/bin/px4 -d -i 1 {PX4_BUILD_DIR}/etc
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
        
        bridge_cmd = f"""
        source {ROS_SETUP}
        export GZ_PARTITION={GZ_PARTITION}
        ros2 run ros_gz_bridge parameter_bridge \
        /world/{SIM_WORLD}/model/x500_1/link/follow_cam_link/sensor/camera_sensor/image@sensor_msgs/msg/Image@gz.msgs.Image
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
        
        ros_node_path = os.path.join(BACKEND_DIR, "ros_node.py")
        ros_cmd = f"""
        source {ROS_SETUP}
        source {ROS_WS_SETUP}
        export GZ_PARTITION={GZ_PARTITION}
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
        unified_server_path = os.path.join(BACKEND_DIR, "unified_control_server.py")
        
        unified_cmd = f"""
        source {ROS_SETUP}
        source {ROS_WS_SETUP}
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

    # Some children ignore SIGTERM (rclpy swallows it while the websocket loop in
    # ros_node.py keeps running), which leaves ports 9001/8765 busy for the next start.
    if processes:
        time.sleep(3)
    for p in processes:
        p.poll()  # reap an exited group leader so only real leftovers match
        try:
            os.killpg(p.pid, signal.SIGKILL)
            print(f"✓ Force-killed leftover process group {p.pid}")
        except ProcessLookupError:
            pass
        except Exception as e:
            print(f"⚠ Could not force-kill process group {p.pid}: {e}")

    processes = []
    simulation_status = {"running": False, "stage": "idle", "progress": 0}
    print("✓ SIMULATION STOPPED\n")