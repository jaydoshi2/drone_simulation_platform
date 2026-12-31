# Drone Simulation Platform

Comprehensive simulation and control platform for multirotor drones combining PX4 SITL, Gazebo, ROS2 (Humble), MAVLink, and a React-based frontend for visualization and control.

---

## Project Overview

This repository contains a full-stack drone simulation and control platform. It couples a Python-based backend (simulation orchestration, PX4 offboard control, ROS2 nodes, MAVLink interfaces, camera streaming, and path tuning) with a React + Vite frontend for telemetry, live 3D trajectory visualization, and control inputs.

The platform is intended for rapid simulation and testing of autonomous flight behaviours using PX4 SITL and Gazebo, while providing a live, interactive UI for monitoring and commanding drones.

## Highlights

- PX4 SITL integration and offboard control
- Gazebo-based physics and sensor simulation
- ROS2 (Humble) nodes and `px4_msgs` message interoperability
- MAVLink-based control and telemetry using `pymavlink`
- Web-based frontend (React + Vite) with live 3D trajectory visualization
- Camera streaming and frontend bridging for telemetry and video
- Path tuning / trajectory utilities (`x500_path_tuner`)

## Technologies Used

- Simulation & Flight Stack:
  - PX4 (SITL)
  - Gazebo (simulated environment and sensors)
  - QGroundControl (optional for monitoring and manual control)
- Middleware & Messaging:
  - ROS2 (Humble)
  - `px4_msgs` (PX4 ↔ ROS2 message definitions)
  - MAVLink (telemetry and command protocol)
- Backend:
  - Python 3.x
  - `pymavlink` for MAVLink interaction
  - ROS2 Python nodes (rclpy) when running ROS interfaces
  - Websocket/HTTP bridge (for frontend-backend transport)
- Frontend:
  - React (JSX)
  - Vite (dev server / build)
  - CSS for UI/visuals
- Tools & Formats:
  - CSV trial trajectory files for offline testing
  - Shell scripts for launching nodes / processes

## Repository Layout

- `backend/` — Python backend and simulation orchestration
  - `main.py` — main backend entrypoint (orchestrates processes)
  - `simulation_manager.py` — launches and manages Gazebo, PX4 SITL, ROS nodes
  - `px4_offboard_server.py` — component that implements offboard setpoint streaming to PX4
  - `pymavlink_control.py` — MAVLink helper utilities and control loops
  - `ros_node.py` — ROS2 node wrappers and topic publishers/subscribers
  - `frontend_bridge.py` — bridges backend telemetry/video to frontend (WebSocket / HTTP)
  - `camera_stream.py` — camera capture and streaming component
  - `drone_commander.py` — high-level mission/command API for issuing trajectories/commands
  - `process_manager.py` — process lifecycle utilities (start/stop checks)
  - `x500_path_tuner.py` / `x500_path_tuner_api.py` — path / trajectory tuning utilities
  - `trial_drone*.csv` — example/trial trajectories for testing
  - `requirements.txt` — Python dependencies
- `frontend/` — React UI and visualization
  - `src/Live3DTrajectory.jsx` — 3D trajectory rendering component
  - `src/SimulationPage.jsx` — main simulation UI page
  - `src/DroneControls.jsx` — control panel for commanding drones
  - `index.html`, `package.json`, `vite.config.js` — frontend scaffolding and build config

## System Design & Architecture

This section explains components and data flow at a high level.

1. Simulation environment
   - Gazebo runs a simulated world and sensors. PX4 SITL connects to the simulated vehicle in Gazebo, exposing telemetry and accepting setpoints.

2. PX4 & ROS2
   - PX4 publishes telemetry and subscribes to setpoints (offboard control). ROS2 (Humble) nodes can subscribe to `px4_msgs` topics and either monitor or bridge these messages to other systems.

3. MAVLink layer
   - `pymavlink_control.py` and related modules use MAVLink to send low-level commands, heartbeat, and parameter updates to PX4 when needed. This layer is optional when using ROS2 `px4_msgs` but useful for direct SITL control and debugging.

4. Backend orchestration
   - `simulation_manager.py` launches Gazebo and PX4, and supervises ROS nodes and helper processes.
   - `px4_offboard_server.py` implements a strategy to stream velocity/position setpoints to PX4 in offboard mode.
   - `drone_commander.py` provides higher-level mission commands (takeoff, land, waypoint sequences) that call the offboard server or MAVLink layer.
   - `x500_path_tuner.py` provides utilities to plan or optimize trajectories; trial CSV files are used for example runs.

5. Telemetry & Video to Frontend
   - `camera_stream.py` captures simulated camera frames (or receives them from Gazebo) and streams via `frontend_bridge.py` to the frontend over WebSocket or HTTP streaming.
   - `frontend_bridge.py` relays telemetry (position, attitude, velocities) and camera frames to the React frontend for live visualization.

6. Frontend UI
   - React components render the live 3D trajectory, HUD telemetry, and allow user commands via `DroneControls.jsx`.
   - The frontend communicates with the backend bridge API/WebSocket to receive updates and send control commands.

Data Flow Summary:

- Gazebo ↔ PX4 SITL: simulated sensors & vehicle state.
- PX4 ↔ Backend: telemetry and setpoints via MAVLink or ROS2 topics.
- Backend ↔ Frontend: telemetry + video via WebSocket/HTTP (bridge).
- User ↔ Frontend ↔ Backend: UI commands (takeoff/land/waypoints) forwarded to `drone_commander.py` which issues offboard commands to PX4.

## Backend Components (detailed)

- `main.py`
  - Entrypoint that can orchestrate startup, parse args, and bring up required processes.
- `simulation_manager.py`
  - Responsible for launching Gazebo, PX4 SITL, and related ROS nodes. Handles process lifecycle and resets.
- `px4_offboard_server.py`
  - Streams offboard setpoints at required rates (e.g., position/velocity). Ensures correct PX4 mode transitions to `OFFBOARD` and arms when safe.
- `pymavlink_control.py`
  - Contains MAVLink helper routines to build/send messages, read telemetry, and manage low-level control loops when ROS is not in use.
- `ros_node.py`
  - Small wrappers for ROS2 nodes or bridges that publish PX4 state to internal services or subscribe to command topics.
- `frontend_bridge.py`
  - Implements a lightweight server (WebSocket or HTTP streaming) to relay telemetry and camera frames to the React frontend.
- `camera_stream.py`
  - Captures or receives camera frames from the simulator and prepares them for streaming (MJPEG / WebRTC optional).
- `drone_commander.py`
  - High-level API used by the frontend or scripts to trigger missions, load CSV trajectories, and set waypoints.
- `x500_path_tuner.py` / `x500_path_tuner_api.py`
  - Path generation and optimization utilities for producing smooth waypoints/trajectories.

## Frontend Components (detailed)

- Built using React and Vite for fast development.
- `Live3DTrajectory.jsx` — renders trajectories and vehicle pose in a 3D canvas (likely using a 3D lib or raw WebGL/three.js wrapper inside React).
- `SimulationPage.jsx` — main display and layout for simulation telemetry, camera, and controls.
- `DroneControls.jsx` — control panel used to send mission commands to the backend (takeoff, land, load CSV, start trajectory).

## Containerised multi-user deployment (Docker)

Every user gets their **own isolated simulation container** (Gazebo + PX4 SITL + Micro XRCE agent + ROS 2 nodes + backend API), created on demand and removed when they stop or go idle.

```
browser ─► frontend (nginx, :3000) ─/api─► gateway ─► dronesim-sess-<id>   (one per user)
                                                   └► dronesim-sess-<id>   ...
```

- **frontend** (`docker/frontend`) – built React app; proxies `/api` (HTTP + WebSocket) to the gateway.
- **gateway** (`docker/gateway/app.py`) – creates/resumes/deletes session containers through the Docker API, proxies each user's HTTP and WebSocket traffic to *their* container only (per-session secret token), enforces `MAX_SESSIONS`, and reaps sessions idle for `IDLE_TIMEOUT_S`. State lives in Docker labels, so the gateway is stateless.
- **session** (`docker/session`) – one container per user. Its own network namespace means ports 8000/9001/8765/8888/14550 never clash between users; `GZ_IP=127.0.0.1`, `ROS_LOCALHOST_ONLY=1`, a unique `GZ_PARTITION` and `ROS_DOMAIN_ID` keep Gazebo/DDS traffic private. CPU, memory and PID limits are applied per container.

The session image reuses the PX4 SITL build, Gazebo models and MicroXRCEAgent already on the host (`docker/scripts/stage_px4.sh` copies them into the build context).

```bash
cp .env.example .env            # optional: MAX_SESSIONS, SESSION_CPUS, SESSION_MEMORY, IDLE_TIMEOUT_S, SESSION_GPU
./scripts/platform.sh up        # stage PX4 runtime, build images, start  → http://localhost:3000
./scripts/platform.sh status    # platform + per-user session containers
./scripts/platform.sh logs
./scripts/platform.sh down      # stop everything, including user sessions
./scripts/platform.sh restage   # after rebuilding PX4 / changing Gazebo models
```
(`make up|down|status|logs|restage` does the same.)

Session API (used by `frontend/src/session.js`): `POST /api/sessions`, `DELETE /api/sessions/{id}`, `GET /api/capacity`, proxied calls at `/api/s/{id}/http/<path>` and `/api/s/{id}/ws/{api|telemetry|control}/<path>`.

Scaling beyond one host: the gateway only needs a Docker endpoint, so sessions can be moved to a Docker Swarm / Kubernetes pool by swapping `_create_container` for a scheduler call. Each session needs about 3 CPU cores and 3–4 GB of RAM. Gazebo uses CPU (llvmpipe) rendering unless `SESSION_GPU=dri` or `nvidia` is set; `nvidia` needs nvidia-container-toolkit.

For local development without Docker, the backend still runs as before (`uvicorn main:app` in `backend/`). It falls back to the host paths, and `npm run dev` proxies `/api` to a gateway on `:8080`.

## Setup & Prerequisites

Recommended environment (tested):

- Ubuntu Linux (20.04 / 22.04 compatible with ROS2 Humble)
- Docker (optional) for PX4/Gazebo setups, or install locally
- ROS2 Humble installed and sourced
- Gazebo (match PX4 SITL recommended versions)
- PX4 firmware (for SITL) and QGroundControl for optional manual monitoring
- Python 3.8+ for backend
- Node.js 16+ / npm or Yarn for frontend

Install Python dependencies:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Install and run the frontend:

```bash
cd frontend
npm install
npm run dev
```

General run sequence (recommended):

1. Start ROS2 core / source ROS2 environment (if using ROS components):

```bash
source /opt/ros/humble/setup.bash
```

2. Launch PX4 SITL + Gazebo world via your preferred method (script or `simulation_manager.py`). Example (pseudo):

```bash
cd backend
python3 simulation_manager.py --launch-default-world
```

3. Start backend bridge and services:

```bash
python3 main.py
```

4. Start frontend dev server and open the UI (usually http://localhost:5173):

```bash
cd frontend
npm run dev
```

5. Use the UI to load trial CSVs or issue commands. The backend `drone_commander.py` will relay commands to PX4.

## Example: Running an offline CSV trial

1. Place or select one of the `backend/trial_drone1.csv` (or `trial_drone2.csv`, ...) files as the mission input.
2. From the frontend UI, use the load trajectory option (or call backend API) to upload the CSV.
3. Start the mission — the backend will stream setpoints to PX4 and the frontend will visualize telemetry.

## Debugging & Tips

- Ensure ROS2 environment is sourced before running ROS-based components.
- Check PX4 console logs and QGroundControl for telemetry/arming issues.
- If using MAVLink directly, verify correct connection strings and ports.
- Camera streaming performance depends on compression and network latency — consider MJPEG for simplicity.

## File Map & Quick References

- Backend entry: [backend/main.py](backend/main.py)
- Simulation manager: [backend/simulation_manager.py](backend/simulation_manager.py)
- PX4 offboard: [backend/px4_offboard_server.py](backend/px4_offboard_server.py)
- MAVLink helpers: [backend/pymavlink_control.py](backend/pymavlink_control.py)
- Frontend bridge: [backend/frontend_bridge.py](backend/frontend_bridge.py)
- Camera stream: [backend/camera_stream.py](backend/camera_stream.py)
- Frontend app: [frontend/src/SimulationPage.jsx](frontend/src/SimulationPage.jsx)
- Live visualization: [frontend/src/Live3DTrajectory.jsx](frontend/src/Live3DTrajectory.jsx)
- Controls: [frontend/src/DroneControls.jsx](frontend/src/DroneControls.jsx)

## Contribution & Next Steps

- Add automated launch files for common scenarios (single drone, multi-drone, sensor suites)
- Improve path tuner to support multiple obstacle-aware planners
- Add unit and integration tests for critical backend modules
- Add optional Docker-based environment to simplify dependency setup

## Licensing & Contact

Add your preferred license file at the repository root (e.g., `LICENSE`). For questions or collaboration, contact the project owner or open an issue.

---

This README provides a complete, professional overview of the project, the technologies used, and actionable steps to run and extend the platform. If you want, I can:

- generate a diagram (PNG/SVG) of the architecture
- add `docker-compose` or a shell launch script to automate startup
- add a `CONTRIBUTING.md` and tests for CI

Which of these would you like me to do next?
