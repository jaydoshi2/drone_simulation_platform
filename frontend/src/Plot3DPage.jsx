import React, { useEffect, useRef, useState, useCallback } from 'react'
import { Canvas, useFrame } from '@react-three/fiber'
import { OrbitControls, Grid } from '@react-three/drei'
import * as THREE from 'three'
import { wsUrl } from './session'

/* ==============================
   DRONE TRAJECTORY
================================ */
function Trajectory({ points }) {
  const lineRef = useRef()
  const materialRef = useRef()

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
      <lineBasicMaterial ref={materialRef} color="#00ff88" linewidth={2} />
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
      {/* X – East (Red) */}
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
      {/* Y – North (Green) */}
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
      {/* Z – Up (Blue) */}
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
  const meshRef = useRef()
  const glowRef = useRef()

  useFrame((state) => {
    if (glowRef.current) {
      const s = 1 + Math.sin(state.clock.elapsedTime * 4) * 0.3
      glowRef.current.scale.set(s, s, s)
    }
  })

  return (
    <group position={position}>
      {/* Inner bright sphere */}
      <mesh ref={meshRef}>
        <sphereGeometry args={[0.12, 16, 16]} />
        <meshStandardMaterial color="#00ff88" emissive="#00ff88" emissiveIntensity={2} />
      </mesh>
      {/* Outer pulsing glow */}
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

/* ==============================
   MAIN PAGE
================================ */
export default function Plot3DPage() {
  const [connected, setConnected] = useState(false)
  const [pose, setPose] = useState(null)

  const [roll, setRoll] = useState(0)
  const [pitch, setPitch] = useState(0)
  const [yaw, setYaw] = useState(0)

  // THIS is the key fix: a counter state that forces re-render when trajectory updates
  const [trajectoryVersion, setTrajectoryVersion] = useState(0)
  const trajectoryRef = useRef([])

  /* ==============================
     TELEMETRY WEBSOCKET
  ================================ */
  useEffect(() => {
    const ws = new WebSocket(wsUrl('telemetry'))

    ws.onopen = () => {
      console.log('✓ Telemetry WebSocket connected')
      setConnected(true)
    }

    ws.onmessage = (e) => {
      try {
        const data = JSON.parse(e.data)

        /* ---------- POSE (PX4 → ENU) ---------- */
        if (data.type === 'pose') {
          const point = new THREE.Vector3(
            data.y ?? 0,      // East
            -(data.z ?? 0),   // Up (negate NED down)
            data.x ?? 0       // North
          )

          trajectoryRef.current.push(point)
          if (trajectoryRef.current.length > 1000) {
            trajectoryRef.current.shift()
          }

          setPose(point.clone())
          // Bump version to force Trajectory to re-render with new points
          setTrajectoryVersion(v => v + 1)
        }

        /* ---------- ATTITUDE ---------- */
        if (data.type === 'attitude') {
          setRoll(data.roll ?? 0)
          setPitch(data.pitch ?? 0)
          setYaw(data.yaw ?? 0)
        }

      } catch (err) {
        console.error('Invalid telemetry data', err)
      }
    }

    ws.onerror = () => setConnected(false)
    ws.onclose = () => setConnected(false)

    return () => ws.close()
  }, [])

  /* ==============================
     WAITING SCREEN
  ================================ */
  if (!pose) {
    return (
      <div style={styles.waiting}>
        <div style={styles.spinner}></div>
        <h2>⏳ Waiting for telemetry…</h2>
        <p>{connected ? 'Connected to PX4 — waiting for position...' : 'Connecting…'}</p>
      </div>
    )
  }

  /* ==============================
     RENDER
  ================================ */
  return (
    <div style={styles.page}>
      {/* HEADER */}
      <div style={styles.header}>
        <h2 style={styles.headerTitle}>🚁 Live 3D Drone Trajectory (ENU)</h2>
        <div style={styles.headerRight}>
          <span style={styles.pointCount}>{trajectoryRef.current.length} pts</span>
          <div style={styles.statusBadge(connected)}>
            ● {connected ? 'LIVE' : 'DISCONNECTED'}
          </div>
          <button style={styles.backBtn} onClick={() => window.location.href = '/simulation'}>
            ← Dashboard
          </button>
        </div>
      </div>

      {/* HUD OVERLAY */}
      <div style={styles.hud}>
        <div style={styles.hudBlock}>
          <div style={styles.hudTitle}>Position (ENU)</div>
          <div>E: <span style={styles.hudValue}>{pose.x.toFixed(3)}</span> m</div>
          <div>N: <span style={styles.hudValue}>{pose.z.toFixed(3)}</span> m</div>
          <div>U: <span style={styles.hudValue}>{pose.y.toFixed(3)}</span> m</div>
        </div>
        <div style={styles.hudDivider}></div>
        <div style={styles.hudBlock}>
          <div style={styles.hudTitle}>Attitude</div>
          <div>Roll:  <span style={styles.hudValue}>{(roll * 180 / Math.PI).toFixed(1)}°</span></div>
          <div>Pitch: <span style={styles.hudValue}>{(pitch * 180 / Math.PI).toFixed(1)}°</span></div>
          <div>Yaw:   <span style={styles.hudValue}>{(yaw * 180 / Math.PI).toFixed(1)}°</span></div>
        </div>
      </div>

      {/* 3D CANVAS */}
      <Canvas
        camera={{ position: [8, 6, 8], fov: 55 }}
        style={styles.canvas}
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

        {/* trajectoryVersion in the key forces unmount/remount and geometry rebuild */}
        <Trajectory key={trajectoryVersion} points={trajectoryRef.current} />

        <CurrentPositionMarker position={pose.toArray()} />

        <DroneAxes
          position={pose.toArray()}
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
    </div>
  )
}

/* ==============================
   STYLES
================================ */
const styles = {
  page: {
    width: '100vw',
    height: '100vh',
    background: '#0a0a12',
    display: 'flex',
    flexDirection: 'column',
    overflow: 'hidden',
    fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif'
  },
  header: {
    padding: '12px 24px',
    display: 'flex',
    justifyContent: 'space-between',
    alignItems: 'center',
    background: 'rgba(15, 15, 30, 0.9)',
    borderBottom: '1px solid rgba(0, 255, 136, 0.2)',
    backdropFilter: 'blur(10px)',
    flexShrink: 0
  },
  headerTitle: {
    margin: 0,
    color: '#00ff88',
    fontSize: '20px',
    fontWeight: 700,
    textShadow: '0 0 12px rgba(0,255,136,0.4)'
  },
  headerRight: {
    display: 'flex',
    alignItems: 'center',
    gap: '12px'
  },
  pointCount: {
    color: '#556',
    fontSize: '13px',
    fontFamily: 'monospace'
  },
  statusBadge: (connected) => ({
    padding: '6px 14px',
    borderRadius: '20px',
    fontSize: '13px',
    fontWeight: 700,
    background: connected ? 'rgba(0,255,136,0.15)' : 'rgba(255,60,60,0.15)',
    color: connected ? '#00ff88' : '#ff4444',
    border: `1px solid ${connected ? '#00ff88' : '#ff4444'}`
  }),
  backBtn: {
    padding: '7px 16px',
    background: 'rgba(102,126,234,0.2)',
    color: '#667eea',
    border: '1px solid rgba(102,126,234,0.4)',
    borderRadius: '6px',
    cursor: 'pointer',
    fontSize: '14px',
    fontWeight: 600,
    transition: 'all 0.2s'
  },
  canvas: {
    flex: 1
  },
  waiting: {
    height: '100vh',
    display: 'flex',
    flexDirection: 'column',
    justifyContent: 'center',
    alignItems: 'center',
    background: '#0a0a12',
    color: '#00ff88',
    fontFamily: 'Arial',
    gap: '20px'
  },
  spinner: {
    width: '60px',
    height: '60px',
    border: '4px solid rgba(0,255,136,0.1)',
    borderTop: '4px solid #00ff88',
    borderRadius: '50%',
    animation: 'spin 1s linear infinite'
  },
  hud: {
    position: 'absolute',
    bottom: '24px',
    left: '24px',
    padding: '14px 18px',
    background: 'rgba(0, 0, 0, 0.7)',
    border: '1px solid rgba(0, 255, 136, 0.25)',
    color: '#00ff88',
    fontFamily: 'monospace',
    fontSize: '13px',
    borderRadius: '10px',
    lineHeight: 1.7,
    pointerEvents: 'none',
    backdropFilter: 'blur(6px)',
    display: 'flex',
    gap: '18px',
    zIndex: 10
  },
  hudBlock: {
    display: 'flex',
    flexDirection: 'column'
  },
  hudTitle: {
    fontWeight: 700,
    fontSize: '11px',
    textTransform: 'uppercase',
    letterSpacing: '1px',
    color: '#00ff88',
    marginBottom: '4px',
    opacity: 0.7
  },
  hudValue: {
    color: '#fff',
    fontWeight: 700
  },
  hudDivider: {
    width: '1px',
    background: 'rgba(0,255,136,0.2)',
    alignSelf: 'stretch'
  }
}