import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter, HashRouter } from 'react-router-dom'
import App from './App'
import './styles.css'

// Wrapped builds (Capacitor Android / Electron desktop) load from local
// files, where BrowserRouter history URLs do not work reliably — use hash
// routing there. The hosted web build keeps clean BrowserRouter URLs.
const Router = import.meta.env.VITE_APP_SHELL === '1' ? HashRouter : BrowserRouter

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <Router>
      <App />
    </Router>
  </React.StrictMode>,
)
