#!/usr/bin/env python3
"""
x500_path_tuner: PX4 SITL A→B path-following trial harness

- Connects to PX4 SITL (default udp://:14540)
- Applies selected PX4 parameters (inner/outer loop) via MAVSDK params
- Flies from (0,0,z_hold) to (L,0,z_hold) at low speed in wind
- Logs cross-track error (XTE), max deviation, settle time after gusts, and writes CSV
- Lands at B, disarms, and exits

Usage (inside ros2_ws, after `pip install mavsdk pyyaml`):

  python3 x500_path_tuner.py --L 20 --speed 0.5 --z 2.0 \
    --param-file ./pid_trial.yaml --outfile ./trial_001.csv

You can omit ROS 2 if you want; this is a plain Python script that you can keep in ros2_ws.


"""
import argparse
import asyncio
import csv
import math
import time
from pathlib import Path

import yaml
from mavsdk import System
from mavsdk.telemetry import LandedState

# --- Parameters you may want to vary from YAML/CLI ---
# Velocity/position gains in PX4 1.13/1.14+ style (names match your list)
PARAM_KEYS = [
    # Inner-rate/attitude (keep once you’ve tuned well)
    "MC_ROLLRATE_D", "MC_ROLLRATE_I", "MC_ROLLRATE_K", "MC_ROLLRATE_MAX", "MC_ROLLRATE_P", "MC_ROLL_P",
    "MC_PITCHRATE_D", "MC_PITCHRATE_I", "MC_PITCHRATE_K", "MC_PITCHRATE_MAX", "MC_PITCHRATE_P", "MC_PITCH_P",
    "MC_YAWRATE_D", "MC_YAWRATE_FF", "MC_YAWRATE_I", "MC_YAWRATE_K", "MC_YAWRATE_MAX", "MC_YAWRATE_P", "MC_YAW_P",
    # Outer (velocity/position)
    "MPC_XY_VEL_D_ACC", "MPC_XY_VEL_I_ACC", "MPC_XY_VEL_P_ACC", "MPC_XY_VEL_MAX",
    "MPC_Z_VEL_D_ACC", "MPC_Z_VEL_I_ACC", "MPC_Z_VEL_P_ACC", "MPC_Z_VEL_MAX_DN", "MPC_Z_VEL_MAX_UP",
]

DEFAULT_PARAMS = {
    # Copy of your provided values (edit freely or via YAML)
    "MC_ROLLRATE_D": 0.0004,
    "MC_ROLLRATE_I": 0.1517478377,
    "MC_ROLLRATE_K": 1.0,
    "MC_ROLLRATE_MAX": 220.0,
    "MC_ROLLRATE_P": 0.1188757867,
    "MC_ROLL_P": 6.5,

    "MC_PITCHRATE_D": 0.0022075023,
    "MC_PITCHRATE_I": 0.1488969028,
    "MC_PITCHRATE_K": 1.0,
    "MC_PITCHRATE_MAX": 220.0,
    "MC_PITCHRATE_P": 0.1118865386,
    "MC_PITCH_P": 6.5,

    "MC_YAWRATE_D": 0.0021977148,
    "MC_YAWRATE_FF": 0.0,
    "MC_YAWRATE_I": 0.1840464324,
    "MC_YAWRATE_K": 1.0,
    "MC_YAWRATE_MAX": 200.0,
    "MC_YAWRATE_P": 0.1885405630,
    "MC_YAW_P": 5.0648498535,

    "MPC_XY_VEL_D_ACC": 0.2,
    "MPC_XY_VEL_I_ACC": 0.4,
    "MPC_XY_VEL_P_ACC": 1.8,
    "MPC_XY_VEL_MAX": 12.0,

    "MPC_Z_VEL_D_ACC": 0.0,
    "MPC_Z_VEL_I_ACC": 2.0,
    "MPC_Z_VEL_P_ACC": 4.0,
    "MPC_Z_VEL_MAX_DN": 1.5,
    "MPC_Z_VEL_MAX_UP": 3.0,
}

# DEFAULT_PARAMS = {
#     # -------- ROLL --------
#     "MC_ROLLRATE_D": 0.0001,        # ↓ less damping → oscillations
#     "MC_ROLLRATE_I": 0.138,          # ↓ slower correction → drift
#     "MC_ROLLRATE_K": 1.0,
#     "MC_ROLLRATE_MAX": 220.0,
#     "MC_ROLLRATE_P": 0.132,          # ↑ sharper response
#     "MC_ROLL_P": 6.9,                # ↑ attitude aggressiveness

#     # -------- PITCH --------
#     "MC_PITCHRATE_D": 0.0018,        # ↓ damping
#     "MC_PITCHRATE_I": 0.136,
#     "MC_PITCHRATE_K": 1.0,
#     "MC_PITCHRATE_MAX": 220.0,
#     "MC_PITCHRATE_P": 0.125,
#     "MC_PITCH_P": 6.9,

#     # -------- YAW --------
#     "MC_YAWRATE_D": 0.0017,
#     "MC_YAWRATE_FF": 0.0,
#     "MC_YAWRATE_I": 0.165,
#     "MC_YAWRATE_K": 1.0,
#     "MC_YAWRATE_MAX": 250.0,
#     "MC_YAWRATE_P": 0.305,           # ↑ yaw oscillations
#     "MC_YAW_P": 5.4,

#     # -------- MPC XY (Path Tracking) --------
#     "MPC_XY_VEL_D_ACC": 0.05,         # ↓ damping → lateral oscillations
#     "MPC_XY_VEL_I_ACC": 0.62,         # ↓ integral → path error
#     "MPC_XY_VEL_P_ACC": 4.0,          # ↑ aggressive accel
#     "MPC_XY_VEL_MAX": 15.0,

#     # -------- MPC Z (Altitude) --------
#     "MPC_Z_VEL_D_ACC": 0.0,
#     "MPC_Z_VEL_I_ACC": 1.6,           # ↓ altitude holding → height loss
#     "MPC_Z_VEL_P_ACC": 3.6,           # ↓ correction authority
#     "MPC_Z_VEL_MAX_DN": 1.8,
#     "MPC_Z_VEL_MAX_UP": 2.7,
# }

# DEFAULT_PARAMS = {
#     "MC_ROLLRATE_D": 0.0002,
#     "MC_ROLLRATE_I": 0.01,
#     "MC_ROLLRATE_K": 1.0,
#     "MC_ROLLRATE_MAX": 180.0,
#     "MC_ROLLRATE_P": 0.15,
#     "MC_ROLL_P": 4.0,

#     "MC_PITCHRATE_D": 0.0002,
#     "MC_PITCHRATE_I": 0.01,
#     "MC_PITCHRATE_K": 1.0,
#     "MC_PITCHRATE_MAX": 180.0,
#     "MC_PITCHRATE_P": 0.15,
#     "MC_PITCH_P": 4.0,

#     "MC_YAWRATE_D": 0.0002,
#     "MC_YAWRATE_FF": 0.0,
#     "MC_YAWRATE_I": 0.01,
#     "MC_YAWRATE_K": 1.0,
#     "MC_YAWRATE_MAX": 150.0,
#     "MC_YAWRATE_P": 0.1,
#     "MC_YAW_P": 3.0,

#     "MPC_XY_VEL_D_ACC": 0.05,
#     "MPC_XY_VEL_I_ACC": 0.05,
#     "MPC_XY_VEL_P_ACC": 0.6,   # very low → path drift
#     "MPC_XY_VEL_MAX": 6.0,

#     "MPC_Z_VEL_D_ACC": 0.0,
#     "MPC_Z_VEL_I_ACC": 0.1,
#     "MPC_Z_VEL_P_ACC": 1.0,
#     "MPC_Z_VEL_MAX_DN": 1.0,
#     "MPC_Z_VEL_MAX_UP": 2.0,
# }
#

async def wait_armable(drone: System):
    async for health in drone.telemetry.health():
        if health.is_global_position_ok and health.is_home_position_ok and health.is_gyrometer_calibration_ok and health.is_accelerometer_calibration_ok and health.is_magnetometer_calibration_ok:
            return
        await asyncio.sleep(0.2)

async def wait_landed(drone: System):
    async for ls in drone.telemetry.landed_state():
        if ls == LandedState.ON_GROUND:
            return
        await asyncio.sleep(0.2)

async def apply_params(drone: System, params: dict):
    # Apply only keys that exist
    for k, v in params.items():
        try:
            if isinstance(v, float) or isinstance(v, int):
                # Prefer float; PX4 coerces
                await drone.param.set_param_float(k, float(v))
            else:
                continue
        except Exception as e:
            print(f"[PARAM] Failed {k}={v}: {e}")
        await asyncio.sleep(0.01)  # be gentle

async def takeoff_to_alt(drone: System, alt: float):
    await drone.action.set_takeoff_altitude(alt)
    await drone.action.arm()
    await drone.action.takeoff()
    # Wait until near target altitude
    while True:
        async for pos in drone.telemetry.position_velocity_ned():
            z = -pos.position.down_m  # NED down is positive; height is -down
            if z >= alt - 0.2:
                return
            break
        await asyncio.sleep(0.2)

async def land_and_disarm(drone: System):
    await drone.action.land()
    await wait_landed(drone)
    try:
        await drone.action.disarm()
    except Exception:
        pass

def cross_track_error(p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    """Signed cross-track error from point p to line a->b in NE plane (meters).
       Positive if error is to the left of direction a->b.
    """
    ax, ay = a
    bx, by = b
    px, py = p
    abx, aby = (bx - ax), (by - ay)
    apx, apy = (px - ax), (py - ay)
    ab2 = abx*abx + aby*aby
    if ab2 < 1e-6:
        return 0.0
    # Perpendicular distance using 2D cross-product magnitude divided by |AB|
    cross = abx*apy - aby*apx
    return cross / math.sqrt(ab2)

async def run_trial(
    system_addr: str,
    L: float,
    speed: float,
    z_hold: float,
    params: dict,
    outfile: Path = None,  # Make it optional with default None
    settle_band: float = 0.15,
):
    drone = System()
    await drone.connect(system_address=system_addr)

    print("[INFO] Waiting for armable...")
    await wait_armable(drone)

    print("[INFO] Applying parameters...")
    await apply_params(drone, params)

    print("[INFO] Takeoff...")
    await takeoff_to_alt(drone, z_hold)

    # Establish A at current position as (0,0), define B=(L,0)
    print("[INFO] Capturing origin as A=(0,0)...")
    async for pv in drone.telemetry.position_velocity_ned():
        A_N = pv.position.north_m
        A_E = pv.position.east_m
        break

    A = (0.0, 0.0)
    B = (L, 0.0)

    # Offboard: send velocity setpoints towards B along the AB direction at constant speed
    from mavsdk.offboard import (OffboardError, VelocityNedYaw)

    # Prime offboard with zero velocity
    await drone.offboard.set_velocity_ned(VelocityNedYaw(0.0, 0.0, 0.0, 0.0))
    try:
        await drone.offboard.start()
    except OffboardError as e:
        print(f"[ERR] Offboard start failed: {e}")
        await land_and_disarm(drone)
        return

    print("[INFO] Flying A→B...")
    start_time = time.time()
    max_abs_xte = 0.0
    last_gust_exit_t = None
    settled_after_gust_s = None

    # CSV logging - ONLY IF outfile is provided
    f = None
    writer = None
    if outfile:
        outfile.parent.mkdir(parents=True, exist_ok=True)
        f = outfile.open("w", newline="")
        writer = csv.writer(f)
        writer.writerow(["t_s", "north_m", "east_m", "down_m", "vN_mps", "vE_mps", "xte_m"])

    # Loop until we pass B by a small tolerance
    reached_B = False
    while True:
        async for pv in drone.telemetry.position_velocity_ned():
            n = pv.position.north_m - A_N
            e = pv.position.east_m - A_E
            d = pv.position.down_m
            xte = cross_track_error((n, e), A, B)
            max_abs_xte = max(max_abs_xte, abs(xte))

            # Detect gust recovery: when |xte| drops back below settle_band after exceeding it
            if abs(xte) > settle_band:
                last_gust_exit_t = None  # we are out of band
            else:
                if last_gust_exit_t is None:
                    last_gust_exit_t = time.time()
                    if settled_after_gust_s is None:
                        settled_after_gust_s = last_gust_exit_t - start_time

            # ONLY write to CSV if writer exists
            if writer:
                writer.writerow([
                    time.time() - start_time,
                    n, e, d, pv.velocity.north_m_s, pv.velocity.east_m_s, xte
                ])

            # Compute velocity command purely along AB (north axis here)
            remaining = L - n
            if remaining <= 0.25:
                reached_B = True
                vN = 0.0
            else:
                vN = min(speed, max(0.0, remaining))
            vE = 0.0

            await drone.offboard.set_velocity_ned(VelocityNedYaw(vN, vE, 0.0, 0.0))
            break

        if reached_B:
            break
        await asyncio.sleep(0.02)  # 50 Hz

    print("[INFO] Reached B (within tolerance). Hover, then land...")
    # Stop
    from mavsdk.offboard import VelocityBodyYawspeed
    await drone.offboard.set_velocity_body(VelocityBodyYawspeed(0.0, 0.0, 0.0, 0.0))
    await asyncio.sleep(1.0)
    try:
        await drone.offboard.stop()
    except OffboardError:
        pass

    await land_and_disarm(drone)
    
    # Close CSV file if it was opened
    if f:
        f.close()

    duration = time.time() - start_time
    print(f"[RESULT] Max |XTE|: {max_abs_xte:.3f} m; Duration: {duration:.1f} s; First settle time ≤{settle_band} m: {settled_after_gust_s if settled_after_gust_s else 'n/a'} s")
    
    # RETURN RESULTS as a dictionary
    return {
        "max_xte_m": round(max_abs_xte, 4),
        "duration_s": round(duration, 2),
        "settle_time_s": round(settled_after_gust_s, 2) if settled_after_gust_s else None,
        "settle_band_m": settle_band,
        "distance_m": L,
        "speed_mps": speed,
        "altitude_m": z_hold
    }
    print("[INFO] Reached B (within tolerance). Hover, then land...")
    # Stop
    from mavsdk.offboard import VelocityBodyYawspeed
    await drone.offboard.set_velocity_body(VelocityBodyYawspeed(0.0, 0.0, 0.0, 0.0))
    await asyncio.sleep(1.0)
    try:
        await drone.offboard.stop()
    except OffboardError:
        pass

    await land_and_disarm(drone)
    # f.close()

    duration = time.time() - start_time
    print(f"[RESULT] Max |XTE|: {max_abs_xte:.3f} m; Duration: {duration:.1f} s; First settle time ≤{settle_band} m: {settled_after_gust_s if settled_after_gust_s else 'n/a'} s")


def load_params(yaml_path: Path | None) -> dict:
    params = DEFAULT_PARAMS.copy()
    if yaml_path and yaml_path.exists():
        with yaml_path.open("r") as f:
            user = yaml.safe_load(f) or {}
            for k, v in user.items():
                if k in PARAM_KEYS:
                    params[k] = float(v)
                else:
                    # allow power-users to pass any param name; PX4 will reject unknowns
                    params[k] = float(v)
    return params

async def main_async():
    parser = argparse.ArgumentParser(description="PX4 A→B path-following PID trial harness")
    parser.add_argument("--addr", default="udp://:14540", help="MAVSDK system address (PX4 SITL default udp://:14540)")
    parser.add_argument("--L", type=float, default=20.0, help="Distance A→B in meters (north)")
    parser.add_argument("--speed", type=float, default=0.5, help="Commanded forward speed (m/s)")
    parser.add_argument("--z", type=float, default=2.0, help="Hold altitude (m AGL)")
    parser.add_argument("--param-file", type=Path, default=None, help="YAML file of PX4 params to apply")
    parser.add_argument("--outfile", type=Path, default=None,
                    help="CSV log output path (optional)")
    parser.add_argument("--settle-band", type=float, default=0.15, help="XTE band (m) counted as \"settled\"")

    args = parser.parse_args()
    params = load_params(args.param_file)
    print ("PRINT PARAMS",params)
    await run_trial(
        system_addr=args.addr,
        L=args.L,
        speed=args.speed,
        z_hold=args.z,
        params=params,
        outfile=args.outfile,   
        settle_band=args.settle_band,
    )

if __name__ == "__main__":
    try:
        asyncio.run(main_async())
    except KeyboardInterrupt:
        pass