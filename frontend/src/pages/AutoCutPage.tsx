import { useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'

type Job = { id:string; project_id:string; source_asset_id:string; state:string; step:string; progress_pct:number; eta_seconds:number|null; error:string; result:any }

export default function AutoCutPage() {
  const nav = useNavigate()
  const [sp] = useSearchParams()
  const projectId = sp.get('projectId') || ''
  const [projects, setProjects] = useState<any[]>([])
  const [assets, setAssets] = useState<any[]>([])
  const [selectedProject, setSelectedProject] = useState(projectId)
  const [assetId, setAssetId] = useState('')
  const [job, setJob] = useState<Job | null>(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [transcriptionProvider, setTranscriptionProvider] = useState('openai')
  const [transcriptionModel, setTranscriptionModel] = useState('')
  const [scoringProvider, setScoringProvider] = useState('gemini')
  const [scoringModel, setScoringModel] = useState('')
  const [language, setLanguage] = useState('')

  useEffect(() => { (async()=>{
    try {
      const p = await api<{projects:any[]}>('/api/projects/')
      setProjects(p.projects)
      const pid = projectId || p.projects[0]?.id || ''
      setSelectedProject(pid)
      if (pid) {
        const a = await api<{assets:any[]}>(`/api/projects/assets/?project_id=${pid}`)
        const vids = a.assets.filter((x:any)=>x.type==='video')
        setAssets(vids); if(vids[0]) setAssetId(vids[0].id)
      }
    } catch(e:any){ setErr(e.message) }
  })() }, [projectId])

  useEffect(() => {
    if (!job || (job.state !== 'queued' && job.state !== 'running')) return
    const t = setInterval(async () => {
      try { const r = await api<{job:Job}>(`/api/ai/autocut/jobs/${job.id}/`); setJob(r.job) } catch {}
    }, 2500)
    return () => clearInterval(t)
  }, [job?.id, job?.state])

  async function start() {
    setErr(''); setBusy(true)
    try {
      const options: Record<string, string> = {}
      if (transcriptionProvider) options.transcription_provider = transcriptionProvider
      if (transcriptionModel.trim()) options.transcription_model = transcriptionModel.trim()
      if (scoringProvider) options.scoring_provider = scoringProvider
      if (scoringModel.trim()) options.scoring_model = scoringModel.trim()
      if (language.trim()) options.language = language.trim()
      const r = await api<{job:Job}>('/api/ai/autocut/start/', { method:'POST', body: JSON.stringify({ project_id: selectedProject, asset_id: assetId, options }) })
      setJob(r.job)
    } catch(e:any) { setErr(e.data?.error || e.message) } finally { setBusy(false) }
  }

  async function cancel() {
    if (!job) return
    await api(`/api/ai/autocut/jobs/${job.id}/cancel/`, { method:'POST' })
    const r = await api<{job:Job}>(`/api/ai/autocut/jobs/${job.id}/`); setJob(r.job)
  }

  return (
    <div className="app">
      <div className="topbar">
        <div className="topbar-left"><button className="btn btn-ghost" onClick={()=>nav(selectedProject?`/editor/${selectedProject}`:'/')}>← Back</button><div style={{fontWeight:600}}>AI Auto Cut</div></div>
        <div className="topbar-right"><a className="btn btn-ghost" href="/settings">AI Keys</a></div>
      </div>
      <div className="page" style={{overflow:'auto', maxWidth:980}}>
        <h1 className="page-title" style={{marginBottom:8}}>Shorts machine</h1>
        <p className="muted" style={{marginBottom:24}}>Import your own video, transcribe it, score the strongest moments, auto-cut into vertical shorts with captions. Results are editable starting points.</p>
        {err && <div className="notice error" style={{marginBottom:16}}>{err}</div>}

        <div className="card" style={{padding:20, marginBottom:20}}>
          <div className="section-title">1. Source</div>
          <div className="row" style={{gap:16, flexWrap:'wrap'}}>
            <div className="field" style={{minWidth:260}}>
              <label>Project</label>
              <select value={selectedProject} onChange={async e=>{ setSelectedProject(e.target.value); const a=await api<{assets:any[]}>(`/api/projects/assets/?project_id=${e.target.value}`); const vids=a.assets.filter((x:any)=>x.type==='video'); setAssets(vids); setAssetId(vids[0]?.id||'') }}>
                {projects.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </div>
            <div className="field" style={{flex:1, minWidth:260}}>
              <label>Source video (uploaded or own-YouTube imported)</label>
              <select value={assetId} onChange={e=>setAssetId(e.target.value)}>
                <option value="">Select a video asset</option>
                {assets.map(a=><option key={a.id} value={a.id}>{a.name} ({Math.round(a.duration_seconds||0)}s)</option>)}
              </select>
            </div>
            <div style={{alignSelf:'end', marginBottom:16}}>
              <button className="btn btn-primary" onClick={start} disabled={busy || !selectedProject || !assetId}>{busy?'Starting...':'Start Auto Cut'}</button>
            </div>
          </div>
          <div className="divider" />
          <div className="section-title">2. AI options (your BYOK keys)</div>
          <div className="row" style={{gap:16, flexWrap:'wrap'}}>
            <div className="field" style={{minWidth:200}}>
              <label>Transcription provider</label>
              <select value={transcriptionProvider} onChange={e=>setTranscriptionProvider(e.target.value)}>
                <option value="openai">OpenAI</option>
                <option value="gemini">Gemini</option>
                <option value="openrouter">OpenRouter</option>
                <option value="custom">Custom</option>
              </select>
            </div>
            <div className="field" style={{flex:1, minWidth:220}}>
              <label>Transcription model (optional)</label>
              <input value={transcriptionModel} onChange={e=>setTranscriptionModel(e.target.value)} placeholder={transcriptionProvider === 'gemini' ? 'gemini-2.0-flash' : 'gpt-4o-mini-transcribe'} />
            </div>
            <div className="field" style={{minWidth:200}}>
              <label>Moment scoring provider</label>
              <select value={scoringProvider} onChange={e=>setScoringProvider(e.target.value)}>
                <option value="gemini">Gemini</option>
                <option value="openrouter">OpenRouter</option>
                <option value="openai">OpenAI</option>
                <option value="custom">Custom</option>
              </select>
            </div>
            <div className="field" style={{flex:1, minWidth:220}}>
              <label>Scoring model (optional)</label>
              <input value={scoringModel} onChange={e=>setScoringModel(e.target.value)} placeholder={scoringProvider === 'openrouter' ? 'google/gemini-2.0-flash-001' : scoringProvider === 'openai' ? 'gpt-4o-mini' : 'gemini-2.0-flash'} />
            </div>
            <div className="field" style={{minWidth:180}}>
              <label>Language hint (optional)</label>
              <input value={language} onChange={e=>setLanguage(e.target.value)} placeholder="Auto-detect" />
            </div>
          </div>
          <div className="muted" style={{fontSize:12}}>Needs your own AI keys in Settings (transcription + moment scoring). No hidden tool-side AI spend. Blank models use the defaults saved on each key.</div>
        </div>

        {job && (
          <div className="card" style={{padding:20, marginBottom:20}}>
            <div className="row" style={{justifyContent:'space-between', marginBottom:8}}>
              <div className="section-title" style={{margin:0}}>3. Progress</div>
              <span className="badge">{job.state}</span>
            </div>
            <div className="muted" style={{fontSize:12, marginBottom:8}}>Step: {job.step} · {job.progress_pct}%{job.eta_seconds!=null?` · ETA ${job.eta_seconds}s`:''}</div>
            <div className="progress" style={{marginBottom:12}}><div className="progress-fill" style={{width:`${job.progress_pct}%`}} /></div>
            {(job.state==='queued' || job.state==='running') && <button className="btn btn-secondary" onClick={cancel}>Cancel</button>}
            {job.error && <div className="notice error" style={{marginTop:12}}>{job.error}</div>}
          </div>
        )}

        {job && (job.result?.candidates?.length || 0) > 0 && (
          <div className="card" style={{padding:20}}>
            <div className="section-title">4. Candidates</div>
            <div className="list">
              {(job.result.candidates || []).map((c:any) => (
                <div key={c.asset_id} className="list-row">
                  <div style={{flex:1}}>
                    <div style={{fontWeight:600}}>{c.title || 'Candidate'}</div>
                    <div className="muted" style={{fontSize:12}}>Score: {c.score} · {Math.round(c.duration_seconds||0)}s · {c.start}s-{c.end}s{c.caption_count ? ` · ${c.caption_count} editable captions` : ''}</div>
                    <div className="muted" style={{fontSize:12}}>{(c.hashtags||[]).map((h:string)=>`#${h}`).join(' ')}</div>
                  </div>
                  <button className="btn btn-primary" onClick={()=>nav(`/editor/${c.project_id}`)}>Open in editor</button>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}


