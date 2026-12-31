#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# Collects the host's already-built simulation runtime into the Docker build
# context (docker/session/stage/), so the per-user session image runs the
# exact same PX4 build, Gazebo models and XRCE agent that work on this machine.
#
# Override locations with env vars:
#   PX4_DIR        (default ~/PX4/PX4-Autopilot)
#   GZ_MODEL_STORE (default ~/.simulation-gazebo)
#   PX4_MSGS_SRC   (default ~/ros2_ws/src/px4_msgs)
#   XRCE_AGENT     (default: `which MicroXRCEAgent`)
# -----------------------------------------------------------------------------
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
STAGE="$ROOT/docker/session/stage"

PX4_DIR="${PX4_DIR:-$HOME/PX4/PX4-Autopilot}"
PX4_BUILD="$PX4_DIR/build/px4_sitl_default"
GZ_MODEL_STORE="${GZ_MODEL_STORE:-$HOME/.simulation-gazebo}"
PX4_MSGS_SRC="${PX4_MSGS_SRC:-$HOME/ros2_ws/src/px4_msgs}"
XRCE_AGENT="${XRCE_AGENT:-$(command -v MicroXRCEAgent || true)}"

fail() { echo "✗ $*" >&2; exit 1; }
[[ -x "$PX4_BUILD/bin/px4" ]]     || fail "PX4 SITL build not found at $PX4_BUILD (run 'make px4_sitl' in PX4 first)"
[[ -d "$GZ_MODEL_STORE/models" ]] || fail "Gazebo model store not found at $GZ_MODEL_STORE"
[[ -d "$PX4_MSGS_SRC" ]]          || fail "px4_msgs source not found at $PX4_MSGS_SRC"
[[ -n "$XRCE_AGENT" ]]            || fail "MicroXRCEAgent not found on PATH"

echo "→ Staging simulation runtime into $STAGE"
rm -rf "$STAGE"
mkdir -p "$STAGE"/{px4/build/bin,px4/build/gz_plugins,px4/tools,gz,xrce/bin,xrce/lib,ros2_ws/src}

# PX4 SITL runtime: binary + module symlinks, ROMFS etc/ (no 10 GB rootfs logs)
cp -a "$PX4_BUILD/bin/."  "$STAGE/px4/build/bin/"
cp -aL "$PX4_BUILD/etc"   "$STAGE/px4/build/etc"
cp -a "$PX4_BUILD"/src/modules/simulation/gz_plugins/*.so* "$STAGE/px4/build/gz_plugins/"
cp -a "$PX4_DIR/Tools/simulation/gz/simulation-gazebo"     "$STAGE/px4/tools/"
cp -a "$PX4_DIR/src/modules/simulation/gz_bridge/server.config" "$STAGE/px4/server.config"

# Gazebo models / worlds actually used today (includes the follow-cam x500)
cp -a "$GZ_MODEL_STORE/models" "$GZ_MODEL_STORE/worlds" "$STAGE/gz/"
[[ -f "$GZ_MODEL_STORE/server.config" ]] && cp -a "$GZ_MODEL_STORE/server.config" "$STAGE/gz/"

# Micro XRCE-DDS agent + its /usr/local shared libs
cp -a "$XRCE_AGENT" "$STAGE/xrce/bin/MicroXRCEAgent"
ldd "$XRCE_AGENT" | awk '/\/usr\/local\// {print $3}' | while read -r lib; do
  cp -aL "$lib" "$STAGE/xrce/lib/"
done

# px4_msgs source (built inside the image against ROS 2 Humble)
rsync -a --exclude .git "$PX4_MSGS_SRC" "$STAGE/ros2_ws/src/"

du -sh "$STAGE"
echo "✓ Stage complete"
