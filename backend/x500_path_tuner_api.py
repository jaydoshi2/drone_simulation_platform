#!/usr/bin/env python3
import asyncio
from typing import Dict, Any

# Import from your existing script file
# import x500_path_tuner as tuner  # uses DEFAULT_PARAMS + run_trial() from your file
import x500_path_tuner as tuner  # uses DEFAULT_PARAMS + run_trial() from your file

def build_params(overrides: Dict[str, Any]) -> Dict[str, float]:
    """
    overrides should include ONLY:
      MC_ROLLRATE_{P,I,D}, MC_PITCHRATE_{P,I,D}, MC_YAWRATE_{P,I,D}
    Everything else remains from DEFAULT_PARAMS.
    """
    params = dict(tuner.DEFAULT_PARAMS)

    allowed = {
        "MC_ROLLRATE_P", "MC_ROLLRATE_I", "MC_ROLLRATE_D",
        "MC_PITCHRATE_P", "MC_PITCHRATE_I", "MC_PITCHRATE_D",
        "MC_YAWRATE_P", "MC_YAWRATE_I", "MC_YAWRATE_D",
    }

    for k, v in overrides.items():
        if k in allowed:
            params[k] = float(v)

    return params


async def run_from_api(
    addr: str,
    L: float,
    speed: float,
    z: float,
    pid_overrides: Dict[str, Any],
    callback=None  # ADD THIS
):
    params = build_params(pid_overrides)

    result = await tuner.run_trial(  # CAPTURE RESULT
        system_addr=addr,
        L=L,
        speed=speed,
        z_hold=z,
        params=params,
        outfile=None,
        settle_band=0.15,
    )
    
    # CALL CALLBACK WITH RESULTS
    if callback:
        await callback(result)
    
    return result


def start_in_background(addr: str, L: float, speed: float, z: float, pid_overrides: Dict[str, Any], callback=None):  # ADD callback
    import threading
    def _runner():
        asyncio.run(run_from_api(addr, L, speed, z, pid_overrides, callback))  # PASS callback
    threading.Thread(target=_runner, daemon=True).start()