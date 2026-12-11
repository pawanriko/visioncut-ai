import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import { useAuthStore } from '../store/auth'

type Project = { id: string; name: string; updated_at: string; duration_seconds: number; aspect_ratio: string }

export default function HomePage() {
  const nav = useNavigate()
  const { user, logout } = useAuthStore()
  const [projects, setProjects] = useState<Project[]>([])
  const [name, setName] = useState('Untitled project')
  const [err, setErr] = useState('')
  const [importUrl, setImportUrl] = useState('')
  const [busy, setBusy] = useState('')

  async function load() {
    const data = await api<{projects: Project[]}>('/api/projects/')
    setProjects(data.projects)
  }
  useEffect(() => { load().catch((e)=>setErr(e.message)) }, [])

  async function createProject() {
    setBusy('create'); setErr('')
    try {
      const data = await api<{project: Project}>('/api/projects/', { method:'POST', body: JSON.stringify({ name }) })
      nav(`/editor/${data.project.id}`)
    } catch(e:any){ setErr(e.message) } finally { setBusy('') }
  }

  async function duplicateProject(project: Project) {
    setBusy(`dup-${project.id}`); setErr('')
    try {
      const data = await api<{ project: Project }>(`/api/projects/${project.id}/duplicate/`, { method: 'POST' })
      setProjects((current) => [data.project, ...current])
    } catch (e: any) { setErr(e.data?.error || e.message) } finally { setBusy('') }
  }

  async function deleteProject(project: Project) {
    if (!window.confirm(`Delete "${project.name}"? This removes the project and its timeline. Uploaded media files are kept in storage.`)) return
    setBusy(`del-${project.id}`); setErr('')
    try {
      await api(`/api/projects/${project.id}/`, { method: 'DELETE' })
      setProjects((current) => current.filter((p) => p.id !== project.id))
    } catch (e: any) { setErr(e.data?.error || e.message) } finally { setBusy('') }
  }

  async function importYoutube() {
    if (!importUrl.trim()) return
    setBusy('yt'); setErr('')
    try {
      // create a project, then import into it
      const p = await api<{project: Project}>('/api/projects/', { method:'POST', body: JSON.stringify({ name: 'YouTube import' }) })
      await api('/api/projects/import/youtube/', { method:'POST', body: JSON.stringify({ url: importUrl.trim(), project_id: p.project.id }) })
      nav(`/editor/${p.project.id}`)
    } catch(e:any){ setErr(e.message) } finally { setBusy('') }
  }

  return (
    <div className="app">
      <div className="topbar">
        <div className="topbar-left">
          <div style={{fontWeight:600, fontSize:14}}>AI Video Editor</div>
        </div>
        <div className="topbar-right">
          <button className="btn btn-ghost" onClick={()=>nav('/renders')}>Render jobs</button>
          <button className="btn btn-ghost" onClick={()=>nav('/settings')}>Settings</button>
          <span className="muted" style={{fontSize:12}}>{user?.username}</span>
          <button className="btn btn-secondary" onClick={logout}>Log out</button>
        </div>
      </div>
      <div className="page" style={{overflow:'auto'}}>
        <div className="page-header">
          <h1 className="page-title">Projects</h1>
          <div className="row">
            <input value={name} onChange={e=>setName(e.target.value)} placeholder="Project name" style={{width:220}} />
            <button className="btn btn-primary" onClick={createProject} disabled={busy==='create'}>{busy==='create'?'Creating…':'New Project'}</button>
          </div>
        </div>

        {err && <div className="notice error" style={{marginBottom:16}}>{err}</div>}

        <div className="card" style={{padding:16, marginBottom:24}}>
          <div className="section-title">Import</div>
          <div className="muted" style={{marginBottom:12, fontSize:12}}>Upload a video file in the editor, or paste a link to your own YouTube video (ownership verified via your connected channel).</div>
          <div className="row">
            <input value={importUrl} onChange={e=>setImportUrl(e.target.value)} placeholder="Paste your own YouTube video link" style={{flex:1}} />
            <button className="btn btn-secondary" onClick={importYoutube} disabled={busy==='yt' || !importUrl.trim()}>{busy==='yt'?'Importing…':'Import own YouTube link'}</button>
          </div>
        </div>

        <div className="grid">
          {projects.map(p => (
            <div key={p.id} className="card project-card" onClick={()=>nav(`/editor/${p.id}`)}>
              <div className="thumb">{p.aspect_ratio}</div>
              <div className="card-body">
                <div className="card-title">{p.name}</div>
                <div className="card-meta">Edited {new Date(p.updated_at).toLocaleString()} · {Math.round(p.duration_seconds||0)}s</div>
                <div className="row" style={{gap:8, marginTop:10}} onClick={(e) => e.stopPropagation()}>
                  <button className="btn btn-secondary" onClick={() => duplicateProject(p)} disabled={busy === `dup-${p.id}` || busy === `del-${p.id}`}>
                    {busy === `dup-${p.id}` ? 'Duplicating...' : 'Duplicate'}
                  </button>
                  <button className="btn btn-ghost" onClick={() => deleteProject(p)} disabled={busy === `dup-${p.id}` || busy === `del-${p.id}`}>
                    {busy === `del-${p.id}` ? 'Deleting...' : 'Delete'}
                  </button>
                </div>
              </div>
            </div>
          ))}
          {projects.length === 0 && <div className="muted">No projects yet. Create one to start editing.</div>}
        </div>
      </div>
    </div>
  )
}
