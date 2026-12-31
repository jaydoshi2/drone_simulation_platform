import React, { useEffect, useState, useRef } from 'react'
import { Canvas, useFrame } from '@react-three/fiber'
import { OrbitControls, Grid } from '@react-three/drei'
import * as THREE from 'three'
import './simulation.css'
import { wsUrl, apiFetch, endSession } from './session'

/* ==============================
   DRONE TRAJECTORY
================================ */
function Trajectory({ points }) {
  const lineRef = useRef()

  useEffect(() => {
    if (!lineRef.current) return

    const geometry = lineRef.current.geometry
    geometry.dispose()

    if (points.length < 2) {
      geometry.setAttribute(
        'position',
        new THREE.BufferAttribute(new Float32Array([0, 0, 0, 0, 0, 0]), 3)
      )
      return
    }

    const positions = new Float32Array(points.length * 3)
    for (let i = 0; i < points.length; i++) {
      positions[i * 3] = points[i].x
      positions[i * 3 + 1] = points[i].y
      positions[i * 3 + 2] = points[i].z
    }

    geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3))
    geometry.computeBoundingSphere()
  }, [points])

  return (
    <line ref={lineRef}>
      <bufferGeometry>
        <bufferAttribute
          attach="attributes-position"
          count={2}
          array={new Float32Array([0, 0, 0, 0, 0, 0])}
          itemSize={3}
        />
      </bufferGeometry>
      <lineBasicMaterial color="#00ff88" linewidth={2} />
    </line>
  )
}

/* ==============================
   DRONE AXES + YAW (ENU)
================================ */
function DroneAxes({ position, yaw, roll, pitch }) {
  const groupRef = useRef()

  useEffect(() => {
    if (groupRef.current) {
      groupRef.current.rotation.set(roll, yaw, pitch)
    }
  }, [roll, yaw, pitch])

  return (
    <group ref={groupRef} position={position}>
      <primitive
        object={new THREE.ArrowHelper(
          new THREE.Vector3(1, 0, 0),
          new THREE.Vector3(0, 0, 0),
          0.9,
          0xff0000,
          0.25,
          0.15
        )}
      />
      <primitive
        object={new THREE.ArrowHelper(
          new THREE.Vector3(0, 1, 0),
          new THREE.Vector3(0, 0, 0),
          0.9,
          0x00ff00,
          0.25,
          0.15
        )}
      />
      <primitive
        object={new THREE.ArrowHelper(
          new THREE.Vector3(0, 0, 1),
          new THREE.Vector3(0, 0, 0),
          0.7,
          0x0000ff,
          0.2,
          0.12
        )}
      />
    </group>
  )
}

/* ==============================
   GLOW SPHERE AT CURRENT POS
================================ */
function CurrentPositionMarker({ position }) {
  const glowRef = useRef()

  useFrame((state) => {
    if (glowRef.current) {
      const s = 1 + Math.sin(state.clock.elapsedTime * 4) * 0.3
      glowRef.current.scale.set(s, s, s)
    }
  })

  return (
    <group position={position}>
      <mesh>
        <sphereGeometry args={[0.12, 16, 16]} />
        <meshStandardMaterial color="#00ff88" emissive="#00ff88" emissiveIntensity={2} />
      </mesh>
      <mesh ref={glowRef}>
        <sphereGeometry args={[0.25, 16, 16]} />
        <meshStandardMaterial
          color="#00ff88"
          emissive="#00ff88"
          emissiveIntensity={0.5}
          transparent={true}
          opacity={0.3}
        />
      </mesh>
    </group>
  )
}

/* ===============================
   KEY → COMMAND MAPPING
================================ */
const KEY_MAP = {
  ArrowUp:    { vx: 1.0 },   // Forward
  ArrowDown:  { vx: -1.0 },  // Backward
  ArrowRight: { vy: 1.0 },   // Right strafe
  ArrowLeft:  { vy: -1.0 },  // Left strafe

  w: { vz: -0.7 },           // Up (NED: negative is up)
  s: { vz: 0.7 },            // Down

  a: { yaw: -30.0 },         // Yaw CCW (deg/s)
  d: { yaw: 30.0 }           // Yaw CW (deg/s)
}



/* ==============================
   MAIN SIMULATION PAGE
================================ */
export default function SimulationPage() {
  const [progress, setProgress] = useState(0)
  const [stage, setStage] = useState('Initializing')
  const [message, setMessage] = useState('Connecting to backend...')
  const [isReady, setIsReady] = useState(false)

  const [pose, setPose] = useState(null)
  const [status, setStatus] = useState(null)
  const [imageData, setImageData] = useState(null)
  const [connected, setConnected] = useState(false)

  const [offboardResult, setOffboardResult] = useState(null)

  // Control mode: "PID" or "MANUAL"
  const [mode, setMode] = useState("PID")
  
  // ✅ CRITICAL FIX: Use REF instead of state for real-time key tracking
  const keysPressedRef = useRef({})
  const [, forceUpdate] = useState(0) // For UI updates only
  
  const manualWsRef = useRef(null)

  // 3D Visualization states
  const [roll, setRoll] = useState(0)
  const [pitch, setPitch] = useState(0)
  const [yaw, setYaw] = useState(0)
  const [pose3D, setPose3D] = useState(null)
  const [trajectoryVersion, setTrajectoryVersion] = useState(0)
  const trajectoryRef = useRef([])

  // MAVSDK Offboard config
  const [addr, setAddr] = useState('udp://:14541')
  const [L, setL] = useState(20)
  const [speed, setSpeed] = useState(0.5)
  const [z, setZ] = useState(2.0)

  const [pid, setPid] = useState({
    MC_ROLLRATE_P: 0.1188757867,
    MC_ROLLRATE_I: 0.1517478377,
    MC_ROLLRATE_D: 0.0004,
    MC_PITCHRATE_P: 0.1118865386,
    MC_PITCHRATE_I: 0.1488969028,
    MC_PITCHRATE_D: 0.0022075023,
    MC_YAWRATE_P: 0.1885405630,
    MC_YAWRATE_I: 0.1840464324,
    MC_YAWRATE_D: 0.0021977148
  })

  // Progress WS
  useEffect(() => {
    const ws = new WebSocket(wsUrl('api', '/ws/progress'))
    ws.onopen = () => console.log('✓ Progress WebSocket connected')
    ws.onmessage = (e) => {
      const data = JSON.parse(e.data)
      setStage(data.stage)
      setProgress(data.progress)
      setMessage(data.message)
      if (data.progress === 100) {
        setTimeout(() => setIsReady(true), 1500)
      }
    }
    ws.onerror = () => setMessage('Connection error - check if backend is running')
    return () => ws.close()
  }, [])

  // Telemetry WS
  useEffect(() => {
    if (!isReady) return
    const ws = new WebSocket(wsUrl('telemetry'))
    ws.onopen = () => {
      console.log('✓ Telemetry WebSocket connected')
      setConnected(true)
    }
    ws.onmessage = (e) => {
      try {
        const data = JSON.parse(e.data)

        if (data.type === 'pose') {
          setPose(data)

          const point = new THREE.Vector3(
            data.y ?? 0,
            -(data.z ?? 0),
            data.x ?? 0
          )

          trajectoryRef.current.push(point)
          if (trajectoryRef.current.length > 1000) {
            trajectoryRef.current.shift()
          }

          setPose3D(point.clone())
          setTrajectoryVersion(v => v + 1)
        }
        else if (data.type === 'status') {
          setStatus(data)
        }
        else if (data.type === 'image') {
          setImageData(data.data)
        }
        else if (data.type === 'attitude') {
          setRoll(data.roll ?? 0)
          setPitch(data.pitch ?? 0)
          setYaw(data.yaw ?? 0)
        }
      } catch (err) {
        console.error('Invalid telemetry message:', err)
      }
    }
    ws.onerror = () => setConnected(false)
    ws.onclose = () => setConnected(false)
    return () => ws.close()
  }, [isReady])

  // Offboard Result WS
  useEffect(() => {
    if (!isReady) return
    const ws = new WebSocket(wsUrl('api', '/ws/offboard_result'))
    ws.onopen = () => console.log('✓ Offboard Result WebSocket connected')
    ws.onmessage = (e) => {
      try {
        const data = JSON.parse(e.data)
        if (data.type === 'offboard_complete') {
          setOffboardResult(data.result)
        }
      } catch (err) {
        console.error('Invalid offboard result message:', err)
      }
    }
    ws.onerror = () => console.error('Offboard result WS error')
    ws.onclose = () => console.log('Offboard result WS closed')
    return () => ws.close()
  }, [isReady])

  /* ===============================
     MANUAL CONTROL WebSocket
  ================================ */
  useEffect(() => {
const connectManualWS = () => {
  manualWsRef.current = new WebSocket(wsUrl('control'))

  manualWsRef.current.onopen = () => {
    console.log("✅ Manual control WebSocket connected")
  }

  manualWsRef.current.onclose = () => {
    console.log("❌ Manual control WS closed — retrying in 1s")
    setTimeout(connectManualWS, 1000)
  }

  manualWsRef.current.onerror = () => {
    manualWsRef.current.close()
  }
}

connectManualWS()

  }, [])

  /* ===============================
     KEYBOARD HANDLING (FIXED)
  ================================ */
  useEffect(() => {
    if (mode !== "MANUAL") return

    const keyDown = (e) => {
      if (KEY_MAP[e.key]) {
        e.preventDefault()
        // ✅ CRITICAL FIX: Write directly to ref (no setState)
        keysPressedRef.current[e.key] = true
        forceUpdate(v => v + 1) // Force UI update for visual feedback
      }
    }

    const keyUp = (e) => {
      if (KEY_MAP[e.key]) {
        e.preventDefault()
        // ✅ CRITICAL FIX: Delete from ref (no setState)
        delete keysPressedRef.current[e.key]
        forceUpdate(v => v + 1) // Force UI update
        
        // ✅ SAFETY: Send zero command when all keys released
        if (Object.keys(keysPressedRef.current).length === 0) {
          if (manualWsRef.current?.readyState === WebSocket.OPEN) {
            manualWsRef.current.send(JSON.stringify({
              type: "velocity",
              vx: 0, vy: 0, vz: 0, yaw: 0
            }))
          }
        }
      }
    }

    window.addEventListener("keydown", keyDown)
    window.addEventListener("keyup", keyUp)

    return () => {
      window.removeEventListener("keydown", keyDown)
      window.removeEventListener("keyup", keyUp)
    }
  }, [mode])

  /* ===============================
     SEND COMMANDS (FIXED)
  ================================ */
  useEffect(() => {
    if (mode !== "MANUAL") return
    if (!manualWsRef.current) return

    const sendLoop = setInterval(() => {
      const cmd = { vx: 0, vy: 0, vz: 0, yaw: 0 }

      // ✅ CRITICAL FIX: Read from REF, not state
      Object.keys(keysPressedRef.current).forEach((key) => {
        const delta = KEY_MAP[key]
        if (!delta) return
        cmd.vx += delta.vx || 0
        cmd.vy += delta.vy || 0
        cmd.vz += delta.vz || 0
        cmd.yaw += delta.yaw || 0
      })

      if (manualWsRef.current?.readyState === WebSocket.OPEN) {
        manualWsRef.current.send(JSON.stringify({
          type: "velocity",
          ...cmd
        }))
      }
    }, 50) // 50 Hz

    return () => clearInterval(sendLoop)
  }, [mode])

  const stopSimulation = async () => {
    try {
      // Send zero velocity before stopping
      if (manualWsRef.current?.readyState === WebSocket.OPEN) {
        manualWsRef.current.send(JSON.stringify({
          type: "velocity",
          vx: 0, vy: 0, vz: 0, yaw: 0
        }))
      }
      
      await apiFetch('/stop_model', { method: 'POST' })
      await endSession()
      window.location.href = '/'
    } catch (err) {
      console.error('Failed to stop simulation:', err)
    }
  }

  const getArmingState = (state) => {
    const states = {
      0: 'Init',
      1: 'Standby',
      2: 'Armed',
      3: 'Standby Error',
      4: 'Shutdown',
      5: 'In Air Restore'
    }
    return states[state] || `State ${state}`
  }

  const getNavState = (state) => {
    const states = {
      0: 'Manual',
      1: 'Altitude Control',
      2: 'Position Control',
      3: 'Auto Mission',
      4: 'Auto Loiter',
      5: 'Auto RTL',
      6: 'RC Recover',
      14: 'Offboard',
      17: 'Auto Takeoff'
    }
    return states[state] || `State ${state}`
  }

  const updatePid = (key, value) => {
    setPid((prev) => ({ ...prev, [key]: value }))
  }

  const startOffboard = async () => {
    try {
      const payload = {
        addr,
        L: Number(L),
        speed: Number(speed),
        z: Number(z),
        pid: Object.fromEntries(Object.entries(pid).map(([k, v]) => [k, Number(v)]))
      }

      const res = await apiFetch('/start_offboard', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      })

      const data = await res.json()
      console.log('Start offboard response:', data)
      alert('Started MAVSDK offboard run. Check backend terminal for logs.')
    } catch (err) {
      console.error('Failed to start offboard:', err)
      alert('Failed to start offboard (see console).')
    }
  }

  const getArmingStatusClass = (state) => {
    if (state === 2) return 'status-armed'
    if (state === 1) return 'status-standby'
    return 'status-other'
  }

  /* ===============================
     MODE TOGGLE
  ================================ */
  const toggleMode = () => {
    const newMode = mode === "PID" ? "MANUAL" : "PID"
    setMode(newMode)
    
    // Stop drone immediately on mode switch
    if (manualWsRef.current?.readyState === WebSocket.OPEN) {
      manualWsRef.current.send(
        JSON.stringify({
          type: "velocity",
          vx: 0,
          vy: 0,
          vz: 0,
          yaw: 0
        })
      )
    }
    
    // Clear any pressed keys
    keysPressedRef.current = {}
    forceUpdate(v => v + 1)
  }

  // Helper to get current keys (for UI display)
  const currentKeys = Object.keys(keysPressedRef.current)

  // Calculate current command for display
  const getCurrentCommand = () => {
    const cmd = { vx: 0, vy: 0, vz: 0, yaw: 0 }
    currentKeys.forEach((key) => {
      const delta = KEY_MAP[key]
      if (!delta) return
      cmd.vx += delta.vx || 0
      cmd.vy += delta.vy || 0
      cmd.vz += delta.vz || 0
      cmd.yaw += delta.yaw || 0
    })
    return cmd
  }

  const currentCmd = getCurrentCommand()

  // RESULT MODAL
  const ResultModal = () => {
    if (!offboardResult) return null

    return (
      <div className="modal-overlay" onClick={() => setOffboardResult(null)}>
        <div className="modal-content" onClick={(e) => e.stopPropagation()}>
          <h2>🎯 Offboard Mission Complete</h2>
          <div className="result-data">
            {Object.entries(offboardResult).map(([key, value]) => (
              <div key={key} className="result-item">
                <strong>{key.replace(/_/g, ' ')}:</strong>
                <span>
                  {value === null ? 'N/A' :
                   typeof value === 'number' ? value.toFixed(4) :
                   value}
                </span>
              </div>
            ))}
          </div>
          <button className="close-modal-btn" onClick={() => setOffboardResult(null)}>
            Close
          </button>
        </div>
      </div>
    )
  }

  // LOADING SCREEN
  if (!isReady) {
    return (
      <div className="simulation-page">
        <div className="loading-container">
          <h1>🚁 Initializing Simulation</h1>

          <div className="progress-bar">
            <div className="progress-fill" style={{ width: `${progress}%` }}>
              <span className="progress-text">{progress}%</span>
            </div>
          </div>

          <div className="stage-info">
            <h2>{stage}</h2>
            <p>{message}</p>
          </div>

          <div className="debug-log">
            <h3>System Status</h3>
            <div className="log-item">
              <span className={progress >= 25 ? 'complete' : 'pending'}>
                ✓ Connecting to backend...
              </span>
            </div>
            <div className="log-item">
              <span className={progress >= 50 ? 'complete' : 'pending'}>
                ✓ Loading PX4 simulation...
              </span>
            </div>
            <div className="log-item">
              <span className={progress >= 75 ? 'complete' : 'pending'}>
                ✓ Establishing telemetry link...
              </span>
            </div>
            <div className="log-item">
              <span className={progress >= 100 ? 'complete' : 'pending'}>
                ✓ Ready for flight!
              </span>
            </div>
          </div>
        </div>
      </div>
    )
  }

  // MAIN SIMULATION INTERFACE
  return (
    <div className="simulation-page">
      <div className="telemetry-container-with-3d">

        {/* HEADER */}
        <div className="telemetry-header">
          <div>
            <h1>🚁 Drone Simulation Dashboard</h1>
            <div className="header-subtitle">Real-time telemetry and control</div>
          </div>
          <div className="header-status">
            <div className={`mode-badge ${mode === "MANUAL" ? "manual-active" : "pid-active"}`}>
              {mode === "MANUAL" ? "🎮 MANUAL" : "🤖 PID"}
            </div>
            <div className={`connection-status ${connected ? 'connected' : 'disconnected'}`}>
              {connected ? '● Connected' : '● Disconnected'}
            </div>
            <button className="mode-toggle-btn" onClick={toggleMode}>
              {mode === "PID" ? "Switch to Manual" : "Switch to PID"}
            </button>
            <button className="stop-btn" onClick={stopSimulation}>
              Stop Simulation
            </button>
          </div>
        </div>

        {/* MAIN CONTENT: 3D VIS LEFT + TELEMETRY RIGHT */}
        <div className="main-content-split">

          {/* LEFT: 3D VISUALIZATION */}
          <div className="visualization-section">
            <div className="card-3d">
              <div className="card-3d-header">
                <h3>🌐 Live 3D Trajectory (ENU)</h3>
                <span className="trajectory-points-count">{trajectoryRef.current.length} pts</span>
              </div>

              {pose3D ? (
                <div className="canvas-container">
                  <Canvas
                    camera={{ position: [8, 6, 8], fov: 55 }}
                    style={{ width: '100%', height: '100%' }}
                  >
                    <ambientLight intensity={0.5} />
                    <directionalLight position={[5, 10, 5]} intensity={0.8} />
                    <pointLight position={[0, 5, 0]} color="#00ff88" intensity={0.4} />

                    <Grid
                      args={[40, 40]}
                      cellSize={1}
                      cellColor="#222233"
                      sectionSize={5}
                      sectionColor="#333355"
                      sectionThickness={1}
                      fadeDistance={50}
                    />

                    <axesHelper args={[5]} />

                    <Trajectory key={trajectoryVersion} points={trajectoryRef.current} />

                    <CurrentPositionMarker position={pose3D.toArray()} />

                    <DroneAxes
                      position={pose3D.toArray()}
                      yaw={yaw}
                      roll={roll}
                      pitch={pitch}
                    />

                    <OrbitControls
                      makeDefault
                      autoRotate={false}
                      enablePan={true}
                      enableZoom={true}
                    />
                  </Canvas>

                  {/* 3D HUD Overlay */}
                  <div className="hud-3d">
                    <div className="hud-section">
                      <div className="hud-title">Position (ENU)</div>
                      <div>E: {pose3D.x.toFixed(3)} m</div>
                      <div>N: {pose3D.z.toFixed(3)} m</div>
                      <div>U: {pose3D.y.toFixed(3)} m</div>
                    </div>
                    <div className="hud-divider"></div>
                    <div className="hud-section">
                      <div className="hud-title">Attitude</div>
                      <div>Roll:  {(roll * 180 / Math.PI).toFixed(1)}°</div>
                      <div>Pitch: {(pitch * 180 / Math.PI).toFixed(1)}°</div>
                      <div>Yaw:   {(yaw * 180 / Math.PI).toFixed(1)}°</div>
                    </div>
                  </div>

                  {/* Manual Control HUD (only visible in MANUAL mode) */}
                  {mode === "MANUAL" && (
                    <div className="manual-hud">
                      <div className="manual-hud-title">🎮 Manual Control Active</div>
                      <div className="manual-keys">
                        <div className="key-group">
                          <span className={currentKeys.includes('ArrowUp') ? 'key-active' : 'key-inactive'}>↑</span>
                          <span>Forward</span>
                        </div>
                        <div className="key-group">
                          <span className={currentKeys.includes('ArrowDown') ? 'key-active' : 'key-inactive'}>↓</span>
                          <span>Backward</span>
                        </div>
                        <div className="key-group">
                          <span className={currentKeys.includes('w') ? 'key-active' : 'key-inactive'}>W</span>
                          <span>Up</span>
                        </div>
                        <div className="key-group">
                          <span className={currentKeys.includes('s') ? 'key-active' : 'key-inactive'}>S</span>
                          <span>Down</span>
                        </div>
                        <div className="key-group">
                          <span className={currentKeys.includes('a') ? 'key-active' : 'key-inactive'}>A</span>
                          <span>Left</span>
                        </div>
                        <div className="key-group">
                          <span className={currentKeys.includes('d') ? 'key-active' : 'key-inactive'}>D</span>
                          <span>Right</span>
                        </div>
                        <div className="key-group">
                          <span className={currentKeys.includes('ArrowLeft') ? 'key-active' : 'key-inactive'}>←</span>
                          <span>Yaw L</span>
                        </div>
                        <div className="key-group">
                          <span className={currentKeys.includes('ArrowRight') ? 'key-active' : 'key-inactive'}>→</span>
                          <span>Yaw R</span>
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              ) : (
                <div className="empty-3d">
                  <div className="spinner-3d"></div>
                  <p>Waiting for position data...</p>
                </div>
              )}
            </div>
          </div>

          {/* RIGHT: TELEMETRY GRID OR MANUAL CONTROLS */}
          <div className="telemetry-section">
            {mode === "PID" ? (
              <div className="telemetry-grid-compact">

                {/* CAMERA FEED */}
                <div className="card camera-feed">
                  <h3>📷 Camera Feed</h3>
                  {imageData ? (
                    <img
                      src={`data:image/jpeg;base64,${imageData}`}
                      alt="Drone Camera"
                      className="camera-image"
                    />
                  ) : (
                    <div className="empty">Waiting for camera feed...</div>
                  )}
                </div>

                {/* POSITION & ORIENTATION */}
                <div className="card">
                  <h3>📍 Position & Orientation</h3>
                  {pose ? (
                    <div className="data-grid">
                      <div className="data-item">
                        <label>X Position</label>
                        <span>{pose.x?.toFixed(3)} m</span>
                      </div>
                      <div className="data-item">
                        <label>Y Position</label>
                        <span>{pose.y?.toFixed(3)} m</span>
                      </div>
                      <div className="data-item">
                        <label>Z Position</label>
                        <span>{pose.z?.toFixed(3)} m</span>
                      </div>
                      <div className="data-item">
                        <label>Altitude</label>
                        <span>{Math.abs(pose.z)?.toFixed(3)} m</span>
                      </div>
                      <div className="data-item">
                        <label>Roll</label>
                        <span>{pose.roll?.toFixed(2)}°</span>
                      </div>
                    </div>
                  ) : (
                    <div className="empty">Waiting for position data...</div>
                  )}
                </div>

                {/* VELOCITY */}
                <div className="card">
                  <h3>🎯 Velocity</h3>
                  {pose ? (
                    <div className="data-grid">
                      <div className="data-item">
                        <label>VX</label>
                        <span>{pose.vx?.toFixed(3)} m/s</span>
                      </div>
                      <div className="data-item">
                        <label>VY</label>
                        <span>{pose.vy?.toFixed(3)} m/s</span>
                      </div>
                      <div className="data-item">
                        <label>VZ</label>
                        <span>{pose.vz?.toFixed(3)} m/s</span>
                      </div>
                      <div className="data-item speed-indicator">
                        <label>Ground Speed</label>
                        <span className="speed-value">
                          {Math.sqrt((pose.vx || 0) ** 2 + (pose.vy || 0) ** 2).toFixed(3)} m/s
                        </span>
                      </div>
                    </div>
                  ) : (
                    <div className="empty">Waiting for velocity data...</div>
                  )}
                </div>

                {/* FLIGHT STATUS */}
                <div className="card">
                  <h3>✈️ Flight Status</h3>
                  {status ? (
                    <div className="data-grid">
                      <div className="data-item">
                        <label>Arming State</label>
                        <span className={getArmingStatusClass(status.arming_state)}>
                          {getArmingState(status.arming_state)}
                        </span>
                      </div>
                      <div className="data-item">
                        <label>Navigation Mode</label>
                        <span className="status-ok">{getNavState(status.nav_state)}</span>
                      </div>
                      <div className="data-item">
                        <label>Failsafe</label>
                        <span className={status.failsafe ? 'status-error' : 'status-ok'}>
                          {status.failsafe ? 'ACTIVE' : 'Inactive'}
                        </span>
                      </div>
                      <div className="data-item">
                        <label>System Health</label>
                        <span className="status-ok">Nominal</span>
                      </div>
                    </div>
                  ) : (
                    <div className="empty">Waiting for status data...</div>
                  )}
                </div>

                {/* OFFBOARD CONTROL */}
                <div className="card offboard-control">
                  <h3>🎮 MAVSDK Offboard Control</h3>

                  <div className="control-section">
                    <h4>Connection Settings</h4>
                    <div className="form-group">
                      <label>Connection Address</label>
                      <input
                        type="text"
                        value={addr}
                        onChange={(e) => setAddr(e.target.value)}
                        className="form-input"
                      />
                    </div>
                  </div>

                  <div className="control-section">
                    <h4>Flight Parameters</h4>
                    <div className="params-grid">
                      <div className="form-group">
                        <label>Length (L)</label>
                        <input
                          type="number"
                          value={L}
                          step="1"
                          onChange={(e) => setL(e.target.value)}
                          className="form-input"
                        />
                        <span className="unit">meters</span>
                      </div>
                      <div className="form-group">
                        <label>Speed</label>
                        <input
                          type="number"
                          value={speed}
                          step="0.1"
                          onChange={(e) => setSpeed(e.target.value)}
                          className="form-input"
                        />
                        <span className="unit">m/s</span>
                      </div>
                      <div className="form-group">
                        <label>Altitude (Z)</label>
                        <input
                          type="number"
                          value={z}
                          step="0.1"
                          onChange={(e) => setZ(e.target.value)}
                          className="form-input"
                        />
                        <span className="unit">meters</span>
                      </div>
                    </div>
                  </div>

                  <div className="control-section">
                    <h4>Rate PID Tuning</h4>
                    <div className="pid-section">
                      <div className="pid-group">
                        <h5>Roll Rate</h5>
                        {['MC_ROLLRATE_P', 'MC_ROLLRATE_I', 'MC_ROLLRATE_D'].map((key) => (
                          <div key={key} className="form-group">
                            <label>{key.split('_')[2]}</label>
                            <input
                              type="number"
                              step="0.0001"
                              value={pid[key]}
                              onChange={(e) => updatePid(key, e.target.value)}
                              className="form-input"
                            />
                          </div>
                        ))}
                      </div>

                      <div className="pid-group">
                        <h5>Pitch Rate</h5>
                        {['MC_PITCHRATE_P', 'MC_PITCHRATE_I', 'MC_PITCHRATE_D'].map((key) => (
                          <div key={key} className="form-group">
                            <label>{key.split('_')[2]}</label>
                            <input
                              type="number"
                              step="0.0001"
                              value={pid[key]}
                              onChange={(e) => updatePid(key, e.target.value)}
                              className="form-input"
                            />
                          </div>
                        ))}
                      </div>

                      <div className="pid-group">
                        <h5>Yaw Rate</h5>
                        {['MC_YAWRATE_P', 'MC_YAWRATE_I', 'MC_YAWRATE_D'].map((key) => (
                          <div key={key} className="form-group">
                            <label>{key.split('_')[2]}</label>
                            <input
                              type="number"
                              step="0.0001"
                              value={pid[key]}
                              onChange={(e) => updatePid(key, e.target.value)}
                              className="form-input"
                            />
                          </div>
                        ))}
                      </div>
                    </div>
                  </div>

                  <button
                    className="offboard-btn"
                    disabled={!isReady || !connected}
                    onClick={startOffboard}
                  >
                    {connected ? '🚀 Start Offboard Mode' : '⏸ Waiting for Connection...'}
                  </button>
                </div>

              </div>
            ) : (
              /* MANUAL MODE PANEL */
              <div className="manual-control-panel">
              {/*   <div className="card manual-info-card">
                   <h3>🎮 Manual Keyboard Control</h3>
                   <p className="manual-description">
                     Use your keyboard to control the drone in real-time. Hold keys to move continuously.
                   </p> */}

                  {/* <div className="keyboard-layout"> */}
                    {/* <div className="keyboard-section">
                      <h4>Movement Controls</h4>
                      <div className="key-grid">
                        <div className="key-item">
                          <div className={`key-display ${currentKeys.includes('ArrowUp') ? 'active' : ''}`}>
                            <span className="key-symbol">↑</span>
                          </div>
                          <span className="key-label">Forward</span>
                          <span className="key-speed">1.0 m/s</span>
                        </div>
                        <div className="key-item">
                          <div className={`key-display ${currentKeys.includes('ArrowDown') ? 'active' : ''}`}>
                            <span className="key-symbol">↓</span>
                          </div>
                          <span className="key-label">Backward</span>
                          <span className="key-speed">1.0 m/s</span>
                        </div>
                        <div className="key-item">
                          <div className={`key-display ${currentKeys.includes('w') ? 'active' : ''}`}>
                            <span className="key-symbol">W</span>
                          </div>
                          <span className="key-label">Up</span>
                          <span className="key-speed">0.5 m/s</span>
                        </div>
                        <div className="key-item">
                          <div className={`key-display ${currentKeys.includes('s') ? 'active' : ''}`}>
                            <span className="key-symbol">S</span>
                          </div>
                          <span className="key-label">Down</span>
                          <span className="key-speed">0.5 m/s</span>
                        </div>
                        <div className="key-item">
                          <div className={`key-display ${currentKeys.includes('a') ? 'active' : ''}`}>
                            <span className="key-symbol">A</span>
                          </div>
                          <span className="key-label">Strafe Left</span>
                          <span className="key-speed">1.0 m/s</span>
                        </div>
                        <div className="key-item">
                          <div className={`key-display ${currentKeys.includes('d') ? 'active' : ''}`}>
                            <span className="key-symbol">D</span>
                          </div>
                          <span className="key-label">Strafe Right</span>
                          <span className="key-speed">1.0 m/s</span>
                        </div>
                      </div>
                    </div>

                    <div className="keyboard-section">
                      <h4>Rotation Controls</h4>
                      <div className="key-grid">
                        <div className="key-item">
                          <div className={`key-display ${currentKeys.includes('ArrowLeft') ? 'active' : ''}`}>
                            <span className="key-symbol">←</span>
                          </div>
                          <span className="key-label">Yaw Left</span>
                          <span className="key-speed">1.0 rad/s</span>
                        </div>
                        <div className="key-item">
                          <div className={`key-display ${currentKeys.includes('ArrowRight') ? 'active' : ''}`}>
                            <span className="key-symbol">→</span>
                          </div>
                          <span className="key-label">Yaw Right</span>
                          <span className="key-speed">1.0 rad/s</span>
                        </div>
                      </div>
                    </div> */}

                    {/* <div className="keyboard-section safety-tips">
                      <h4>⚠️ Safety Tips</h4>
                      <ul>
                        <li>Release all keys to stop the drone</li>
                        <li>Multiple keys can be held simultaneously</li>
                        <li>Switch to PID mode for autonomous control</li>
                        <li>Monitor telemetry data in 3D view</li>
                      </ul>
                    </div> */}
                  {/* </div> */}
                {/* </div> */}

                {/* Current Command Display */}
                {/* <div className="card current-command-card">
                  <h3>📡 Current Command</h3>
                  <div className="command-display">
                    <div className="command-item">
                      <label>VX (Forward/Back)</label>
                      <div className="command-bar-container">
                        <div 
                          className="command-bar" 
                          style={{ 
                            width: `${Math.abs(currentCmd.vx) * 50}%`,
                            backgroundColor: currentCmd.vx > 0 ? '#4caf50' : '#f44336'
                          }}
                        />
                      </div>
                      <span className="command-value">{currentCmd.vx.toFixed(1)} m/s</span>
                    </div>

                    <div className="command-item">
                      <label>VY (Strafe)</label>
                      <div className="command-bar-container">
                        <div 
                          className="command-bar" 
                          style={{ 
                            width: `${Math.abs(currentCmd.vy) * 50}%`,
                            backgroundColor: currentCmd.vy > 0 ? '#4caf50' : '#f44336'
                          }}
                        />
                      </div>
                      <span className="command-value">{currentCmd.vy.toFixed(1)} m/s</span>
                    </div>

                    <div className="command-item">
                      <label>VZ (Up/Down)</label>
                      <div className="command-bar-container">
                        <div 
                          className="command-bar" 
                          style={{ 
                            width: `${Math.abs(currentCmd.vz) * 100}%`,
                            backgroundColor: currentCmd.vz < 0 ? '#4caf50' : '#f44336'
                          }}
                        />
                      </div>
                      <span className="command-value">{currentCmd.vz.toFixed(1)} m/s</span>
                    </div>

                    <div className="command-item">
                      <label>Yaw Rate</label>
                      <div className="command-bar-container">
                        <div 
                          className="command-bar" 
                          style={{ 
                            width: `${Math.abs(currentCmd.yaw) * 50}%`,
                            backgroundColor: currentCmd.yaw > 0 ? '#4caf50' : '#f44336'
                          }}
                        />
                      </div>
                      <span className="command-value">{currentCmd.yaw.toFixed(1)} rad/s</span>
                    </div>
                  </div>
                </div> */}


                  <div className="manual-buttons">
                    <button
                      className="arm-btn"
                      onClick={() => {
                        if (manualWsRef.current?.readyState === WebSocket.OPEN) {
                          manualWsRef.current.send(
                            JSON.stringify({
                              type: "arm_takeoff",
                              alt: 2.0
                            })
                          )
                        }
                      }}
                    >
                      ARM + TAKEOFF
                    </button>

                    <button
                      className="land-btn"
                      onClick={() => {
                        if (manualWsRef.current?.readyState === WebSocket.OPEN) {
                          manualWsRef.current.send(
                            JSON.stringify({
                              type: "land"
                            })
                          )
                        }
                      }}
                    >
                      LAND
                    </button>
                  </div>

                {/* Camera Feed in Manual Mode */}
                <div className="card camera-feed">
                  <h3>📷 Camera Feed</h3>
                  {imageData ? (
                    <img
                      src={`data:image/jpeg;base64,${imageData}`}
                      alt="Drone Camera"
                      className="camera-image"
                    />
                  ) : (
                    <div className="empty">Waiting for camera feed...</div>
                  )}
                </div>

                                <div className="card">
                  <h3>📍 Position & Orientation</h3>
                  {pose ? (
                    <div className="data-grid">
                      <div className="data-item">
                        <label>X Position</label>
                        <span>{pose.x?.toFixed(3)} m</span>
                      </div>
                      <div className="data-item">
                        <label>Y Position</label>
                        <span>{pose.y?.toFixed(3)} m</span>
                      </div>
                      <div className="data-item">
                        <label>Z Position</label>
                        <span>{pose.z?.toFixed(3)} m</span>
                      </div>
                      <div className="data-item">
                        <label>Altitude</label>
                        <span>{Math.abs(pose.z)?.toFixed(3)} m</span>
                      </div>
                      <div className="data-item">
                        <label>Roll</label>
                        <span>{pose.roll?.toFixed(2)}°</span>
                      </div>
                    </div>
                  ) : (
                    <div className="empty">Waiting for position data...</div>
                  )}
                </div>

                {/* VELOCITY */}
                <div className="card">
                  <h3>🎯 Velocity</h3>
                  {pose ? (
                    <div className="data-grid">
                      <div className="data-item">
                        <label>VX</label>
                        <span>{pose.vx?.toFixed(3)} m/s</span>
                      </div>
                      <div className="data-item">
                        <label>VY</label>
                        <span>{pose.vy?.toFixed(3)} m/s</span>
                      </div>
                      <div className="data-item">
                        <label>VZ</label>
                        <span>{pose.vz?.toFixed(3)} m/s</span>
                      </div>
                      <div className="data-item speed-indicator">
                        <label>Ground Speed</label>
                        <span className="speed-value">
                          {Math.sqrt((pose.vx || 0) ** 2 + (pose.vy || 0) ** 2).toFixed(3)} m/s
                        </span>
                      </div>
                    </div>
                  ) : (
                    <div className="empty">Waiting for velocity data...</div>
                  )}
                </div>

                {/* FLIGHT STATUS */}
                <div className="card">
                  <h3>✈️ Flight Status</h3>
                  {status ? (
                    <div className="data-grid">
                      <div className="data-item">
                        <label>Arming State</label>
                        <span className={getArmingStatusClass(status.arming_state)}>
                          {getArmingState(status.arming_state)}
                        </span>
                      </div>
                      <div className="data-item">
                        <label>Navigation Mode</label>
                        <span className="status-ok">{getNavState(status.nav_state)}</span>
                      </div>
                      <div className="data-item">
                        <label>Failsafe</label>
                        <span className={status.failsafe ? 'status-error' : 'status-ok'}>
                          {status.failsafe ? 'ACTIVE' : 'Inactive'}
                        </span>
                      </div>
                      <div className="data-item">
                        <label>System Health</label>
                        <span className="status-ok">Nominal</span>
                      </div>
                    </div>
                  ) : (
                    <div className="empty">Waiting for status data...</div>
                  )}
                </div>

              </div>
            )}
          </div>
        </div>
      </div>

      {/* RESULT MODAL */}
      {/* <ResultModal /> */}
    </div>
  )
}
