#!/bin/bash

echo "🛑 Killing all simulation processes..."

# Kill Gazebo
pkill -9 -f "simulation-gazebo"
pkill -9 -f "gz sim"
pkill -9 ruby

# Kill PX4
pkill -9 -f "px4"
pkill -9 -f "PX4"

# Kill MicroXRCE Agent
pkill -9 -f "MicroXRCEAgent"

# Kill ROS Bridge
pkill -9 -f "ros_gz_bridge"netstat -ano | findstr :3001

pkill -9 -f "parameter_bridge"

# Kill ROS Node
pkill -9 -f "ros_node.py"

# Kill any Python processes related to the simulation
pkill -9 -f "drone_simulation"

# Clean up any remaining Gazebo processes
killall -9 gzserver 2>/dev/null
killall -9 gzclient 2>/dev/null

echo "✓ All processes killed"
echo ""
echo "Remaining processes:"
ps aux | grep -E "gazebo|px4|MicroXRCE|ros_gz_bridge|ros_node" | grep -v grep

sudo kill -9 $(sudo lsof -t -i:8765)    