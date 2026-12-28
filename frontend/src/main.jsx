import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter, Routes, Route } from 'react-router-dom'
import App from './App'
import SimulationPage from './SimulationPage'
import Plot3DPage from './Plot3DPage'



ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<App />} />
        <Route path="/simulation" element={<SimulationPage />} />
        {/* // In your router configuration: */}
        <Route path="/plot3d" element={<Plot3DPage />} />
      </Routes>
    </BrowserRouter>
  </React.StrictMode>
)