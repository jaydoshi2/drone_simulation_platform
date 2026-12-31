# =============================================================================
# Per-user simulation session image
#   Gazebo Harmonic + PX4 SITL + Micro XRCE-DDS Agent + ROS 2 Humble + backend
# One container == one user's isolated simulation. Build context: repo root.
# =============================================================================
FROM ros:humble-ros-base-jammy AS base

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1

# Gazebo Harmonic (OSRF repo) + ROS<->GZ bridge + cv_bridge + headless GL
RUN apt-get update && apt-get install -y --no-install-recommends curl gnupg lsb-release ca-certificates \
 && curl -fsSL https://packages.osrfoundation.org/gazebo.gpg -o /usr/share/keyrings/pkgs-osrf-archive-keyring.gpg \
 && echo "deb [arch=amd64 signed-by=/usr/share/keyrings/pkgs-osrf-archive-keyring.gpg] http://packages.osrfoundation.org/gazebo/ubuntu-stable jammy main" \
      > /etc/apt/sources.list.d/gazebo-stable.list \
 && apt-get update && apt-get install -y --no-install-recommends \
      gz-harmonic \
      ros-humble-ros-gzharmonic-bridge \
      ros-humble-cv-bridge \
      python3-opencv python3-pip python3-yaml \
      libegl1 libgl1-mesa-dri libegl-mesa0 \
      libgstreamer1.0-0 libgstreamer-plugins-base1.0-0 \
      tini procps \
 && rm -rf /var/lib/apt/lists/*

COPY docker/session/requirements.txt /tmp/requirements.txt
RUN pip3 install --no-cache-dir -r /tmp/requirements.txt

# ---------------------------------------------------------------------------
# px4_msgs built against Humble
# ---------------------------------------------------------------------------
FROM base AS msgs
COPY docker/session/stage/ros2_ws /opt/ros2_ws
RUN . /opt/ros/humble/setup.sh \
 && cd /opt/ros2_ws && colcon build --cmake-args -DCMAKE_BUILD_TYPE=Release \
 && rm -rf build log

# ---------------------------------------------------------------------------
# Runtime
# ---------------------------------------------------------------------------
FROM base
COPY --from=msgs /opt/ros2_ws/install /opt/ros2_ws/install

# Micro XRCE-DDS agent
COPY docker/session/stage/xrce/bin/MicroXRCEAgent /usr/local/bin/MicroXRCEAgent
COPY docker/session/stage/xrce/lib/ /usr/local/lib/
RUN ldconfig

# PX4 SITL runtime + Gazebo resources
COPY docker/session/stage/px4 /opt/px4
COPY docker/session/stage/gz  /opt/gz
COPY docker/session/gz_env.sh /opt/px4/build/rootfs/gz_env.sh

# The follow camera is rendered at 1920x1080@30Hz on the host model, but the
# telemetry node downsizes every frame to 640x480 anyway. Rendering full HD
# (especially with software GL) stalls Gazebo's sensor step and drags the whole
# simulation – and PX4/MAVSDK with it – far below real time.
# Measured with CPU rendering (llvmpipe, 3 CPUs): 640x480 renders ~4 fps, so
# 5 Hz keeps Gazebo near real time (RTF ~0.85); 15 Hz gives RTF ~0.2.
# With a working GPU (SESSION_GPU=dri|nvidia) build with e.g.
#   --build-arg FOLLOW_CAM_RATE=30 --build-arg LITE_SCENE=0
ARG FOLLOW_CAM_WIDTH=640
ARG FOLLOW_CAM_HEIGHT=480
ARG FOLLOW_CAM_RATE=5
# 1 = drop the animated sky and shadows from the worlds (costly in software GL)
ARG LITE_SCENE=1
RUN sed -i '/<sensor name="camera_sensor"/,/<\/sensor>/{ \
      s#<width>[0-9]*</width>#<width>'"$FOLLOW_CAM_WIDTH"'</width>#; \
      s#<height>[0-9]*</height>#<height>'"$FOLLOW_CAM_HEIGHT"'</height>#; \
      s#<update_rate>[0-9.]*</update_rate>#<update_rate>'"$FOLLOW_CAM_RATE"'</update_rate>#; }' \
      /opt/gz/models/x500/model.sdf \
 && grep -A12 '<sensor name="camera_sensor"' /opt/gz/models/x500/model.sdf | grep -E 'width|height|update_rate' \
 && if [ "$LITE_SCENE" = "1" ]; then \
      for w in /opt/gz/worlds/*.sdf; do \
        python3 -c "import re,sys; p=sys.argv[1]; s=open(p).read(); \
s=re.sub(r'\s*<sky>.*?</sky>','',s,flags=re.S); \
s=s.replace('<shadows>true</shadows>','<shadows>false</shadows>').replace('<cast_shadows>true</cast_shadows>','<cast_shadows>false</cast_shadows>'); \
open(p,'w').write(s)" "$w"; \
      done; \
    fi

# Backend code (no secrets / caches – see .dockerignore)
COPY backend /app/backend
COPY docker/session/entrypoint.sh /entrypoint.sh

RUN useradd -m -u 1000 sim \
 && chmod +x /entrypoint.sh \
 && mkdir -p /opt/px4/build/rootfs \
 && chown -R sim:sim /opt/px4/build/rootfs /app

USER sim
WORKDIR /app/backend

# Paths consumed by backend/process_manager.py.
# GZ_IP / ROS_LOCALHOST_ONLY keep Gazebo transport + ROS 2 DDS inside this container.
ENV PX4_DIR=/opt/px4 \
    PX4_BUILD_DIR=/opt/px4/build \
    PX4_GZ_LAUNCHER=/opt/px4/tools/simulation-gazebo \
    GZ_MODEL_STORE=/opt/gz \
    ROS_WS_SETUP=/opt/ros2_ws/install/setup.bash \
    GZ_IP=127.0.0.1 \
    ROS_LOCALHOST_ONLY=1

EXPOSE 8000 9001 8765
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=3 \
  CMD python3 -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:8000/status', timeout=2)" || exit 1

ENTRYPOINT ["/usr/bin/tini", "--", "/entrypoint.sh"]
