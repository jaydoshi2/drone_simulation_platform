import React, { useEffect, useState, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import './index.css'

export default function App() {
  const navigate = useNavigate()

  const startSimulation = async () => {
    try {
      const res = await fetch('http://localhost:8000/create_model', { method: 'POST' })
      const data = await res.json()
      
      if (data.status === 'starting' || data.status === 'already running') {
        // Navigate to simulation page
        navigate('/simulation')
      }
    } catch (err) {
      console.error('Failed to start simulation:', err)
      alert('Failed to start simulation. Is the backend running?')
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
        <small>Backend: http://localhost:8000 | Telemetry: ws://localhost:9001</small>
      </footer>
    </div>
  )
}