// Per-user simulation session.
// The gateway gives each browser its own isolated simulation container;
// every backend call below is routed to *that* container only.

const KEY = 'dronesim.session'

export function getSession() {
  try {
    return JSON.parse(localStorage.getItem(KEY)) || null
  } catch {
    return null
  }
}

export function clearSession() {
  localStorage.removeItem(KEY)
}

// Create a new session, or resume the one this browser already owns.
export async function ensureSession() {
  const existing = getSession()
  const res = await fetch('/api/sessions', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(existing || {})
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || `Session request failed (${res.status})`)
  }
  const s = await res.json()
  localStorage.setItem(KEY, JSON.stringify({ session_id: s.session_id, token: s.token }))
  return s
}

export async function endSession() {
  const s = getSession()
  if (!s) return
  try {
    await fetch(`/api/sessions/${s.session_id}`, {
      method: 'DELETE',
      headers: { 'X-Session-Token': s.token }
    })
  } finally {
    clearSession()
  }
}

function requireSession() {
  const s = getSession()
  if (!s) throw new Error('No active simulation session')
  return s
}

// fetch() against this user's backend API (FastAPI :8000 in the session container)
export function apiFetch(path, options = {}) {
  const s = requireSession()
  return fetch(`/api/s/${s.session_id}/http${path}`, {
    ...options,
    headers: { ...(options.headers || {}), 'X-Session-Token': s.token }
  })
}

// WebSocket URL for a session service: 'api' (:8000), 'telemetry' (:9001), 'control' (:8765)
export function wsUrl(service, path = '/') {
  const s = requireSession()
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  const p = path.startsWith('/') ? path : `/${path}`
  return `${proto}//${window.location.host}/api/s/${s.session_id}/ws/${service}${p}?token=${encodeURIComponent(s.token)}`
}
