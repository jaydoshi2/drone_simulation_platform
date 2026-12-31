#!/usr/bin/env bash
# Session container entrypoint: runs this user's backend API on :8000.
# The API launches Gazebo / PX4 / XRCE / ROS nodes on demand (POST /create_model),
# all confined to this container's network namespace.
set -e
source /opt/ros/humble/setup.bash
source "${ROS_WS_SETUP}"
echo "[session ${SESSION_ID:-local}] GZ_PARTITION=${GZ_PARTITION} ROS_DOMAIN_ID=${ROS_DOMAIN_ID}"
exec python3 -m uvicorn main:app --host 0.0.0.0 --port 8000 --log-level info
