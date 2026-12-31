import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import App from './App'
import SimulationPage from './SimulationPage'
import Plot3DPage from './Plot3DPage'
import { getSession } from './session'

// Pages that talk to a simulation need this browser's session; otherwise go home to create one
// eslint-disable-next-line react-refresh/only-export-components
const RequireSession = ({ children }) => (getSession() ? children : <Navigate to="/" replace />)



ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<App />} />
        <Route path="/simulation" element={<RequireSession><SimulationPage /></RequireSession>} />
        {/* // In your router configuration: */}
        <Route path="/plot3d" element={<RequireSession><Plot3DPage /></RequireSession>} />
      </Routes>
    </BrowserRouter>
  </React.StrictMode>
)