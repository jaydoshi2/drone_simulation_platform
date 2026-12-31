#!/usr/bin/env bash
# Gazebo environment for the containerised PX4 SITL runtime (mirrors PX4's generated gz_env.sh)
export PX4_GZ_MODELS=/opt/gz/models
export PX4_GZ_WORLDS=/opt/gz/worlds
export PX4_GZ_PLUGINS=/opt/px4/build/gz_plugins
export PX4_GZ_SERVER_CONFIG=/opt/px4/server.config

export GZ_SIM_RESOURCE_PATH=${GZ_SIM_RESOURCE_PATH:+$GZ_SIM_RESOURCE_PATH:}$PX4_GZ_MODELS:$PX4_GZ_WORLDS
export GZ_SIM_SYSTEM_PLUGIN_PATH=${GZ_SIM_SYSTEM_PLUGIN_PATH:+$GZ_SIM_SYSTEM_PLUGIN_PATH:}$PX4_GZ_PLUGINS
export GZ_SIM_SERVER_CONFIG_PATH=$PX4_GZ_SERVER_CONFIG
