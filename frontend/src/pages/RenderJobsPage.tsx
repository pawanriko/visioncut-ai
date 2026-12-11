import { useEffect, useState } from 'react'
import { api } from '../api/client'

type Job = { id:string; state:string; progress_pct:number; eta_seconds:number|null; error:string; download_url:string; duration_seconds:number; resolution:string; aspect_ratio:string; created_at:string; updated_at:string }

export default function RenderJobsPage() {
  const [jobs, setJobs] = useState<Job[]>([])
  const [err, setErr] = useState('')
  const [cancelingId, setCancelingId] = useState('')
  const [ent, setEnt] = useState<{credits_remaining:number}|null>(null)

  async function load() {
    const [j, e] = await Promise.all([
      api<{jobs: Job[]}>('/api/renders/'),
      api<{entitlement:{credits_remaining:number}}>('/api/renders/entitlement/').catch(()=>({entitlement:{credits_remaining:0}})),
    ])
    setJobs(j.jobs); setEnt(e.entitlement)
  }
  useEffect(()=>{ load().catch(e=>setErr(e.message)); const t=setInterval(()=>load().catch(()=>{}), 4000); return ()=>clearInterval(t) }, [])

  async function cancelJob(id: string) {
    setCancelingId(id); setErr('')
    try {
      await api(`/api/renders/${id}/cancel/`, { method: 'POST' })
      await load()
    } catch (e: any) {
      setErr(e.data?.error || e.message)
    } finally {
      setCancelingId('')
    }
  }

  return (
    <div className="app">
      <div className="topbar">
        <div className="topbar-left"><a href="/" className="btn btn-ghost">← Projects</a><div style={{fontWeight:600}}>Render jobs</div></div>
        <div className="topbar-right"><span className="muted">Long-render credits: {ent?.credits_remaining ?? 0}</span></div>
      </div>
      <div className="page" style={{overflow:'auto'}}>
        <h1 className="page-title" style={{marginBottom:8}}>Render jobs</h1>
        <p className="muted" style={{marginBottom:24}}>Long-video server renders are a paid feature (uses server compute). Short exports (≤ 2 minutes) are free in the browser.</p>
        {err && <div className="notice error" style={{marginBottom:16}}>{err}</div>}
        <div className="list">
          {jobs.map(j => (
            <div key={j.id} className="list-row">
              <div style={{flex:1}}>
                <div className="row" style={{justifyContent:'space-between'}}>
                  <div style={{fontWeight:500}}>{j.resolution} {j.aspect_ratio} · {Math.round(j.duration_seconds||0)}s</div>
                  <span className="badge">{j.state}</span>
                </div>
                <div className="progress" style={{margin:'10px 0'}}><div className="progress-fill" style={{width:`${j.progress_pct||0}%`}} /></div>
                <div className="muted" style={{fontSize:12}}>
                  {j.progress_pct}% {j.eta_seconds!=null ? `· ETA ${j.eta_seconds}s` : ''} {j.error ? `· ${j.error}` : ''}
                </div>
              </div>
              <div className="row">
                {(j.state === 'queued' || j.state === 'running') && (
                  <button className="btn btn-secondary" onClick={() => cancelJob(j.id)} disabled={cancelingId === j.id}>
                    {cancelingId === j.id ? 'Canceling...' : 'Cancel'}
                  </button>
                )}
                {j.download_url && <a className="btn btn-secondary" href={j.download_url} target="_blank" rel="noreferrer">Download</a>}
              </div>
            </div>
          ))}
          {jobs.length===0 && <div className="muted">No render jobs yet.</div>}
        </div>
      </div>
    </div>
  )
}
