import { Navigate, Route, Routes } from 'react-router-dom'
import { Component, useEffect, type ReactNode } from 'react'
import { useAuthStore } from './store/auth'
import AuthPage from './pages/AuthPage'
import HomePage from './pages/HomePage'
import EditorPage from './pages/EditorPage'
import AutoCutPage from './pages/AutoCutPage'
import TemplatesPage from './pages/TemplatesPage'
import ExportPage from './pages/ExportPage'
import PublishPage from './pages/PublishPage'
import RenderJobsPage from './pages/RenderJobsPage'
import SettingsPage from './pages/SettingsPage'

class ErrorBoundary extends Component<{ children: ReactNode }, { hasError: boolean }> {
  state = { hasError: false }
  static getDerivedStateFromError() { return { hasError: true } }
  componentDidCatch(error: Error) { console.error('VisionCut AI render error:', error) }
  render() {
    if (this.state.hasError) {
      return (
        <div className="auth-page">
          <div className="auth-card" style={{ textAlign: 'center' }}>
            <h1 className="auth-title">Something went wrong</h1>
            <p className="muted" style={{ marginBottom: 16 }}>The editor hit an unexpected error. Your project autosaves on the server — reloading usually recovers your work.</p>
            <button className="btn btn-primary" onClick={() => location.reload()}>Reload VisionCut AI</button>
          </div>
        </div>
      )
    }
    return this.props.children
  }
}

export default function App() {
  const { user, loading, fetchSession } = useAuthStore()
  useEffect(() => { fetchSession() }, [fetchSession])

  if (loading) {
    return <div className="auth-page"><div className="muted">Loading…</div></div>
  }

  return (
    <ErrorBoundary>
    <Routes>
      <Route path="/auth" element={user ? <Navigate to="/" replace /> : <AuthPage />} />
      <Route path="/" element={user ? <HomePage /> : <Navigate to="/auth" replace />} />
      <Route path="/editor/:projectId" element={user ? <EditorPage /> : <Navigate to="/auth" replace />} />
      <Route path="/autocut" element={user ? <AutoCutPage /> : <Navigate to="/auth" replace />} />
      <Route path="/templates" element={user ? <TemplatesPage /> : <Navigate to="/auth" replace />} />
      <Route path="/export/:projectId" element={user ? <ExportPage /> : <Navigate to="/auth" replace />} />
      <Route path="/publish/:projectId" element={user ? <PublishPage /> : <Navigate to="/auth" replace />} />
      <Route path="/renders" element={user ? <RenderJobsPage /> : <Navigate to="/auth" replace />} />
      <Route path="/settings" element={user ? <SettingsPage /> : <Navigate to="/auth" replace />} />
      <Route path="*" element={<Navigate to={user ? '/' : '/auth'} replace />} />
    </Routes>
    </ErrorBoundary>
  )
}
