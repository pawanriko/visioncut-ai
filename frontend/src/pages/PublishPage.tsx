import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../api/client'

export default function PublishPage() {
  const { projectId } = useParams()
  const nav = useNavigate()
  const [assets, setAssets] = useState<any[]>([])
  const [assetId, setAssetId] = useState('')
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [tags, setTags] = useState('')
  const [privacy, setPrivacy] = useState('private')
  const [publishAt, setPublishAt] = useState('')
  const [containsSynthetic, setContainsSynthetic] = useState(true)
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  const [yt, setYt] = useState<any>({connected:false, configured:false, channel:null})

  useEffect(() => {
    (async () => {
      try {
        const [a, y] = await Promise.all([
          api<{assets:any[]}>(`/api/projects/assets/?project_id=${projectId}`),
          api<any>('/api/publishing/youtube/status/').catch(()=>({connected:false,configured:false,channel:null})),
        ])
        const videos = a.assets.filter((x: any) => x.type === 'video')
        setAssets(videos)
        if (videos.length) { setAssetId(videos[0].id); setTitle(videos[0].name.replace(/\.[^.]+$/, '')) }
        setYt(y)
      } catch(e:any) { setErr(e.message) }
    })()
  }, [projectId])

  async function publishYoutube() {
    setBusy(true); setErr(''); setMsg('')
    try {
      const res = await api<{job:any}>('/api/publishing/youtube/upload/', { method:'POST', body: JSON.stringify({
        asset_id: assetId, project_id: projectId, title, description, tags, privacy, publish_at: publishAt,
        contains_synthetic_media: containsSynthetic,
      }) })
      setMsg(`Uploaded to YouTube: ${res.job.remote_url || res.job.remote_id}`)
    } catch(e:any) {
      setErr(e.data?.error || e.message)
    } finally { setBusy(false) }
  }

  return (
    <div className="app">
      <div className="topbar">
        <div className="topbar-left"><button className="btn btn-ghost" onClick={()=>nav(`/editor/${projectId}`)}>← Editor</button><div style={{fontWeight:600}}>Publish</div></div>
        <div className="topbar-right"></div>
      </div>
      <div className="page" style={{overflow:'auto', maxWidth:860}}>
        <h1 className="page-title" style={{marginBottom:16}}>Publish</h1>
        {err && <div className="notice error" style={{marginBottom:16}}>{err}</div>}
        {msg && <div className="notice ok" style={{marginBottom:16}}>{msg}</div>}

        <div className="card" style={{padding:20, marginBottom:20}}>
          <div className="row" style={{gap:8, marginBottom:16}}>
            <span className="btn btn-primary">YouTube</span>
            <span className="btn btn-secondary" style={{opacity:0.6}}>Instagram (Phase 2)</span>
          </div>

          {!yt.connected && <div className="notice warn" style={{marginBottom:16}}>Connect your YouTube channel in Settings before publishing. {yt.configured ? '' : '(Server YouTube OAuth is not configured yet.)'} <a href="/settings" style={{textDecoration:'underline'}}>Open Settings</a></div>}

          <div className="field"><label>Video asset</label>
            <select value={assetId} onChange={e=>setAssetId(e.target.value)}>
              <option value="">Select an exported/uploaded video asset</option>
              {assets.map((a: any) => (
                <option key={a.id} value={a.id}>
                  {a.name}{a.duration_seconds ? ` (${Math.round(a.duration_seconds)}s)` : ''}{a.metadata?.kind === 'browser_export' ? ' · browser export' : a.metadata?.kind === 'server_render' ? ' · server render' : ''}
                </option>
              ))}
            </select>
          </div>
          <div className="field"><label>Title</label><input value={title} onChange={e=>setTitle(e.target.value)} /></div>
          <div className="field"><label>Description</label><textarea value={description} onChange={e=>setDescription(e.target.value)} rows={4} /></div>
          <div className="field"><label>Tags (comma separated)</label><input value={tags} onChange={e=>setTags(e.target.value)} /></div>
          <div className="row" style={{gap:16}}>
            <div className="field" style={{flex:1}}><label>Privacy</label>
              <select value={privacy} onChange={e=>setPrivacy(e.target.value)}>
                <option value="private">Private</option>
                <option value="unlisted">Unlisted</option>
                <option value="public">Public</option>
              </select>
            </div>
            <div className="field" style={{flex:1}}><label>Schedule (publishAt, ISO/RFC3339)</label><input value={publishAt} onChange={e=>setPublishAt(e.target.value)} placeholder="2026-12-20T09:00:00+05:30" /></div>
          </div>
          <label className="row" style={{marginBottom:16, gap:8}}>
            <input type="checkbox" checked={containsSynthetic} onChange={e=>setContainsSynthetic(e.target.checked)} style={{width:16,height:16}} />
            <span className="muted" style={{fontSize:12}}>This video contains AI-edited/synthetic media (sets YouTube containsSyntheticMedia disclosure)</span>
          </label>
          <div className="notice" style={{fontSize:12, marginBottom:16}}>Safety: review before publishing. No mass publishing of near-identical template videos. Private by default with publishAt scheduling.</div>
          <button className="btn btn-primary" onClick={publishYoutube} disabled={busy || !assetId || !yt.connected}>{busy?'Publishing...':'Publish to YouTube'}</button>
        </div>
      </div>
    </div>
  )
}
