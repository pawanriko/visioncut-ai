import { useState } from 'react'
import { useAuthStore } from '../store/auth'

export default function AuthPage() {
  const { login, signup } = useAuthStore()
  const [mode, setMode] = useState<'login' | 'signup'>('login')
  const [username, setUsername] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true); setError('')
    try {
      if (mode === 'login') await login(username, password)
      else await signup(username, email, password)
    } catch (err: any) {
      setError(err.message || 'Something went wrong')
    } finally { setBusy(false) }
  }

  return (
    <div className="auth-page">
      <form className="auth-card" onSubmit={submit}>
        <h1 className="auth-title">AI Video Editor</h1>
        <div className="field">
          <label>Username</label>
          <input value={username} onChange={e => setUsername(e.target.value)} autoComplete="username" />
        </div>
        {mode === 'signup' && (
          <div className="field">
            <label>Email (optional)</label>
            <input value={email} onChange={e => setEmail(e.target.value)} autoComplete="email" />
          </div>
        )}
        <div className="field">
          <label>Password</label>
          <input type="password" value={password} onChange={e => setPassword(e.target.value)} autoComplete={mode==='login'?'current-password':'new-password'} />
        </div>
        {error && <div className="notice error" style={{marginBottom:16}}>{error}</div>}
        <button className="btn btn-primary" style={{width:'100%'}} disabled={busy || !username || !password}>
          {busy ? 'Please wait…' : (mode === 'login' ? 'Log in' : 'Create account')}
        </button>
        <div style={{marginTop:16, textAlign:'center'}}>
          <button type="button" className="btn btn-ghost" onClick={() => setMode(mode==='login'?'signup':'login')}>
            {mode === 'login' ? 'Need an account? Sign up' : 'Already have an account? Log in'}
          </button>
        </div>
      </form>
    </div>
  )
}
