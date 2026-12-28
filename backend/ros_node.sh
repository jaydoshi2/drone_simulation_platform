#!/bin/bash

# Source ROS2 environment
source /opt/ros/humble/setup.bash
source ~/ros2_ws/install/setup.bash

# Set Gazebo partition
export GZ_PARTITION=user1_px4_1

# Get the directory of this script
DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"

# Run the Python script
python3 "$DIR/ros_node.py"