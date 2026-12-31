import React, { useState } from 'react'
import './droneControls.css'
import { apiFetch } from './session'

export default function DroneControls({ connected, status }) {
  const [controlMode, setControlMode] = useState('position') // 'position' or 'velocity'
  const [altitude, setAltitude] = useState(2.0)
  const [speed, setSpeed] = useState(0.5)

  const isArmed = status?.arming_state === 2

  const sendCommand = async (command, params = {}) => {
    try {
      const response = await apiFetch('/drone_command', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ command, ...params })
      })
      const data = await response.json()
      console.log('Command response:', data)
      return data
    } catch (err) {
      console.error('Failed to send command:', err)
    }
  }

  const handleArm = () => sendCommand('arm')
  const handleDisarm = () => sendCommand('disarm')
  const handleTakeoff = () => sendCommand('takeoff', { altitude })
  const handleLand = () => sendCommand('land')
  const handleReturnToLaunch = () => sendCommand('rtl')
  
  // Movement controls
  const handleMoveForward = () => sendCommand('move', { direction: 'forward', speed })
  const handleMoveBackward = () => sendCommand('move', { direction: 'backward', speed })
  const handleMoveLeft = () => sendCommand('move', { direction: 'left', speed })
  const handleMoveRight = () => sendCommand('move', { direction: 'right', speed })
  const handleMoveUp = () => sendCommand('move', { direction: 'up', speed })
  const handleMoveDown = () => sendCommand('move', { direction: 'down', speed })
  
  // Yaw controls
  const handleYawLeft = () => sendCommand('yaw', { direction: 'left', rate: 30 })
  const handleYawRight = () => sendCommand('yaw', { direction: 'right', rate: 30 })
  
  // Stop
  const handleStop = () => sendCommand('stop')

  if (!connected) {
    return (
      <div className="drone-controls disabled">
        <h3>🎮 Drone Controls</h3>
        <div className="empty">Connect to enable controls</div>
      </div>
    )
  }

  return (
    <div className="drone-controls">
      <h3>🎮 Drone Controls</h3>
      
      {/* Status Indicator */}
      <div className="control-status">
        <div className={`status-indicator ${isArmed ? 'armed' : 'disarmed'}`}>
          {isArmed ? '🟢 ARMED' : '🔴 DISARMED'}
        </div>
      </div>

      {/* Arm/Disarm Section */}
      <div className="control-section">
        <h4>⚡ System</h4>
        <div className="button-group">
          <button 
            className="control-btn arm-btn" 
            onClick={handleArm}
            disabled={isArmed}
          >
            🔓 ARM
          </button>
          <button 
            className="control-btn disarm-btn" 
            onClick={handleDisarm}
            disabled={!isArmed}
          >
            🔒 DISARM
          </button>
        </div>
      </div>

      {/* Flight Mode Section */}
      <div className="control-section">
        <h4>🚁 Flight Commands</h4>
        <div className="flight-params">
          <label>
            Altitude (m):
            <input 
              type="number" 
              value={altitude} 
              onChange={(e) => setAltitude(parseFloat(e.target.value))}
              min="0.5"
              max="10"
              step="0.5"
            />
          </label>
          <label>
            Speed (m/s):
            <input 
              type="number" 
              value={speed} 
              onChange={(e) => setSpeed(parseFloat(e.target.value))}
              min="0.1"
              max="2"
              step="0.1"
            />
          </label>
        </div>
        <div className="button-group">
          <button 
            className="control-btn takeoff-btn" 
            onClick={handleTakeoff}
            disabled={!isArmed}
          >
            🛫 TAKEOFF
          </button>
          <button 
            className="control-btn land-btn" 
            onClick={handleLand}
            disabled={!isArmed}
          >
            🛬 LAND
          </button>
          <button 
            className="control-btn rtl-btn" 
            onClick={handleReturnToLaunch}
            disabled={!isArmed}
          >
            🏠 RTL
          </button>
        </div>
      </div>

      {/* Movement Controls */}
      <div className="control-section">
        <h4>🕹️ Movement</h4>
        
        {/* Directional Pad */}
        <div className="movement-grid">
          {/* Up/Down */}
          <div className="vertical-controls">
            <button 
              className="control-btn move-btn up" 
              onClick={handleMoveUp}
              disabled={!isArmed}
            >
              ⬆️ UP
            </button>
            <button 
              className="control-btn move-btn down" 
              onClick={handleMoveDown}
              disabled={!isArmed}
            >
              ⬇️ DOWN
            </button>
          </div>

          {/* Forward/Back/Left/Right */}
          <div className="directional-pad">
            <button 
              className="control-btn move-btn forward" 
              onClick={handleMoveForward}
              disabled={!isArmed}
            >
              ⬆️
            </button>
            <div className="horizontal-row">
              <button 
                className="control-btn move-btn left" 
                onClick={handleMoveLeft}
                disabled={!isArmed}
              >
                ⬅️
              </button>
              <button 
                className="control-btn stop-btn" 
                onClick={handleStop}
                disabled={!isArmed}
              >
                ⏹️
              </button>
              <button 
                className="control-btn move-btn right" 
                onClick={handleMoveRight}
                disabled={!isArmed}
              >
                ➡️
              </button>
            </div>
            <button 
              className="control-btn move-btn backward" 
              onClick={handleMoveBackward}
              disabled={!isArmed}
            >
              ⬇️
            </button>
          </div>

          {/* Yaw Controls */}
          <div className="yaw-controls">
            <button 
              className="control-btn yaw-btn left" 
              onClick={handleYawLeft}
              disabled={!isArmed}
            >
              ↺ LEFT
            </button>
            <button 
              className="control-btn yaw-btn right" 
              onClick={handleYawRight}
              disabled={!isArmed}
            >
              ↻ RIGHT
            </button>
          </div>
        </div>
      </div>

      {/* Emergency Stop */}
      <div className="control-section emergency">
        <button 
          className="control-btn emergency-btn" 
          onClick={handleStop}
        >
          🚨 EMERGENCY STOP
        </button>
      </div>
    </div>
  )
}