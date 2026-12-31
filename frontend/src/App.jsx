import React, { useEffect, useState, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import './index.css'
import { ensureSession, apiFetch } from './session'

export default function App() {
  const navigate = useNavigate()

  const startSimulation = async () => {
    try {
      await ensureSession()
      const res = await apiFetch('/create_model', { method: 'POST' })
      const data = await res.json()
      
      if (data.status === 'starting' || data.status === 'already running') {
        // Navigate to simulation page
        navigate('/simulation')
      }
    } catch (err) {
      console.error('Failed to start simulation:', err)
      alert(`Failed to start simulation: ${err.message}`)
    }
  }

  return (
    <div className="app">
      <header>
        <h1>🚁 Drone Simulation Control</h1>
      </header>

      <section className="home-controls">
        <button className="start-btn" onClick={startSimulation}>
          START SIMULATION
        </button>
        <p className="info">Click to launch the PX4 drone simulation with live telemetry</p>
      </section>

      <footer>
        <small>Each user gets an isolated simulation container</small>
      </footer>
    </div>
  )
}