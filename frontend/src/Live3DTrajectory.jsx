import React, { useEffect, useState } from 'react'
import Plot from 'react-plotly.js'

export default function Live3DTrajectory({ pose }) {
  const [trajectory, setTrajectory] = useState({
    x: [],
    y: [],
    z: []
  })
  const maxPoints = 500

  useEffect(() => {
    if (pose) {
      setTrajectory(prev => {
        const newX = [...prev.x, pose.x]
        const newY = [...prev.y, pose.y]
        const newZ = [...prev.z, pose.z]

        if (newX.length > maxPoints) {
          newX.shift()
          newY.shift()
          newZ.shift()
        }

        return { x: newX, y: newY, z: newZ }
      })
    }
  }, [pose])

  if (!pose) {
    return <div className="empty">Waiting for position data...</div>
  }

  const currentPos = [pose.x, pose.y, pose.z]

  return (
    <div className="trajectory-3d">
      <Plot
        data={[
          {
            type: 'scatter3d',
            mode: 'lines',
            x: trajectory.x,
            y: trajectory.y,
            z: trajectory.z,
            line: {
              color: trajectory.z,
              colorscale: 'Viridis',
              width: 4
            },
            name: 'Trajectory',
            hovertemplate: 'X: %{x:.2f}m<br>Y: %{y:.2f}m<br>Z: %{z:.2f}m<extra></extra>'
          },
          {
            type: 'scatter3d',
            mode: 'markers',
            x: [currentPos[0]],
            y: [currentPos[1]],
            z: [currentPos[2]],
            marker: {
              size: 12,
              color: '#ff0000',
              symbol: 'circle',
              line: {
                color: '#ffffff',
                width: 2
              }
            },
            name: 'Current',
            hovertemplate: 'X: %{x:.2f}m<br>Y: %{y:.2f}m<br>Z: %{z:.2f}m<extra></extra>'
          },
          ...(trajectory.x.length > 0 ? [{
            type: 'scatter3d',
            mode: 'markers',
            x: [trajectory.x[0]],
            y: [trajectory.y[0]],
            z: [trajectory.z[0]],
            marker: {
              size: 10,
              color: '#00ff00',
              symbol: 'diamond'
            },
            name: 'Start'
          }] : [])
        ]}
        layout={{
          autosize: true,
          paper_bgcolor: 'rgba(0,0,0,0)',
          plot_bgcolor: 'rgba(0,0,0,0)',
          margin: { l: 0, r: 0, t: 0, b: 0 },
          scene: {
            xaxis: { title: 'X (m)', gridcolor: '#e0e0e0' },
            yaxis: { title: 'Y (m)', gridcolor: '#e0e0e0' },
            zaxis: { title: 'Z (m)', gridcolor: '#e0e0e0' },
            camera: {
              eye: { x: 1.5, y: 1.5, z: 1.2 }
            },
            aspectmode: 'cube'
          },
          showlegend: true,
          legend: {
            x: 0,
            y: 1,
            bgcolor: 'rgba(255,255,255,0.8)'
          }
        }}
        config={{
          displayModeBar: true,
          displaylogo: false,
          responsive: true
        }}
        style={{ width: '100%', height: '100%' }}
        useResizeHandler={true}
      />
    </div>
  )
}