import React, { useEffect, useState } from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'
import './styles/index.css'
import { requireLogin } from './services/apiClient'

function LegacyEntry() {
  const [ready, setReady] = useState(false)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    fetch('/api/auth/session', { cache: 'no-store', signal: controller.signal }).then(async response => {
      if (!response.ok) throw new Error()
      const { authenticated } = await response.json()
      if (controller.signal.aborted) return
      if (authenticated === true) setReady(true)
      else if (authenticated === false) requireLogin()
      else throw new Error()
    }).catch(() => { if (!controller.signal.aborted) setFailed(true) })
    return () => controller.abort()
  }, [])
  if (failed) return <p role="alert">QuantAgent · HTTP API unavailable. <button onClick={() => window.location.reload()}>Retry</button></p>
  return ready ? <App /> : <p role="status">QuantAgent…</p>
}

ReactDOM.createRoot(document.getElementById('root') as HTMLElement).render(
  <React.StrictMode>
    <LegacyEntry />
  </React.StrictMode>,
)
