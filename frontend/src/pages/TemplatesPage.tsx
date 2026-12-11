import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import { TEMPLATES, TEMPLATE_CATEGORIES, type TemplateDef } from '../assets/templates'

type Project = { id: string; name: string; edl_version?: number }

function defaultTracks() {
  return [
    { id: 'V2', kind: 'video', label: 'Video 2 (overlays, stickers, text)', clips: [] },
    { id: 'V1', kind: 'video', label: 'Video 1 (main clips)', clips: [] },
    { id: 'A1', kind: 'audio', label: 'Audio 1 (music, voiceover)', clips: [] },
    { id: 'A2', kind: 'audio', label: 'Audio 2 (SFX)', clips: [] },
  ]
}

function applyTemplateToEdl(rawEdl: any, template: TemplateDef) {
  const edl = JSON.parse(JSON.stringify(rawEdl || {}))
  if (!Array.isArray(edl.tracks) || edl.tracks.length === 0) edl.tracks = defaultTracks()
  for (const track of edl.tracks) {
    for (const clip of track.clips || []) {
      if (clip.type === 'text' || clip.type === 'caption' || clip.type === 'sticker') {
        if (template.text?.fontFamily) clip.fontFamily = template.text.fontFamily
        if (template.text?.color) clip.color = template.text.color
        if (template.caption?.fontFamily) clip.fontFamily = template.caption.fontFamily
        if (template.caption?.fontSize) clip.fontSize = template.caption.fontSize
        if (template.caption?.background) clip.background = template.caption.background
      }
      if (clip.type === 'video' || clip.type === 'image') {
        if (template.filter) clip.filter = template.filter
        clip.filterIntensity = template.filterIntensity ?? 100
        if (template.transition) clip.transition = template.transition
        clip.transitionDuration = template.transitionDuration ?? 0.5
      }
    }
  }
  edl.templateId = template.id
  edl.templateName = template.name
  return edl
}

export default function TemplatesPage() {
  const nav = useNavigate()
  const [q, setQ] = useState('')
  const [cat, setCat] = useState('All')
  const [projects, setProjects] = useState<Project[]>([])
  const [selectedProject, setSelectedProject] = useState('')
  const [busyTemplate, setBusyTemplate] = useState('')
  const [appliedProjectId, setAppliedProjectId] = useState('')
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  const items = useMemo(() => TEMPLATES.filter(t => (cat === 'All' || t.category === cat) && (t.name.toLowerCase().includes(q.toLowerCase()) || t.category.toLowerCase().includes(q.toLowerCase()))), [q, cat])

  useEffect(() => {
    api<{ projects: Project[] }>('/api/projects/')
      .then((data) => {
        setProjects(data.projects)
        setSelectedProject(data.projects[0]?.id || '')
      })
      .catch((e: any) => setErr(e.message))
  }, [])

  async function applyTemplate(template: TemplateDef) {
    if (!selectedProject) return
    setBusyTemplate(template.id); setErr(''); setMsg(''); setAppliedProjectId('')
    try {
      const detail = await api<{ project: Project & { edl: any } }>(`/api/projects/${selectedProject}/`)
      const edl = applyTemplateToEdl(detail.project.edl || {}, template)
      await api(`/api/projects/${selectedProject}/autosave/`, {
        method: 'POST',
        body: JSON.stringify({ edl, edl_version: detail.project.edl_version || 1 }),
      })
      const project = projects.find((p) => p.id === selectedProject)
      setAppliedProjectId(selectedProject)
      setMsg(`"${template.name}" applied to ${project?.name || 'project'}. Open it in the editor to review every clip.`)
    } catch (e: any) {
      setErr(e.data?.error || e.message || 'Applying the template failed.')
    } finally {
      setBusyTemplate('')
    }
  }

  return (
    <div className="app">
      <div className="topbar">
        <div className="topbar-left"><button className="btn btn-ghost" onClick={() => nav('/')}>← Projects</button><div style={{fontWeight:600}}>Templates</div></div>
        <div className="topbar-right"></div>
      </div>
      <div className="page" style={{overflow:'auto'}}>
        <div className="page-header">
          <div>
            <h1 className="page-title">Templates</h1>
            <div className="muted" style={{marginTop:4}}>One click applies the text, caption, transition and filter look to a project. Every affected clip stays editable in the editor.</div>
          </div>
        </div>

        <div className="card" style={{padding:16, marginBottom:20}}>
          <div className="row" style={{gap:12, flexWrap:'wrap', alignItems:'end'}}>
            <div className="field" style={{minWidth:280, flex:1}}>
              <label>Apply to project</label>
              <select value={selectedProject} onChange={(e) => { setSelectedProject(e.target.value); setMsg(''); setAppliedProjectId('') }}>
                <option value="">Select a project</option>
                {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </div>
            <input placeholder="Search templates" value={q} onChange={e=>setQ(e.target.value)} />
            <select value={cat} onChange={e=>setCat(e.target.value)}>
              {TEMPLATE_CATEGORIES.map(c=><option key={c} value={c}>{c}</option>)}
            </select>
          </div>
          {projects.length === 0 && <div className="muted" style={{fontSize:12, marginTop:10}}>Create a project first, then apply a template to it here or from inside the editor.</div>}
        </div>

        {err && <div className="notice error" style={{marginBottom:16}}>{err}</div>}
        {msg && (
          <div className="notice ok" style={{marginBottom:16}}>
            {msg}{' '}
            {appliedProjectId && <button className="btn btn-secondary" onClick={() => nav(`/editor/${appliedProjectId}`)}>Open in editor</button>}
          </div>
        )}

        <div className="grid">
          {items.map(t => (
            <div key={t.id} className="card" style={{padding:16}}>
              <div className="thumb" style={{marginBottom:12, borderRadius:6, border:'1px solid #2a2a2a'}}>{t.name}</div>
              <div style={{fontWeight:600, marginBottom:4}}>{t.name}</div>
              <div className="muted" style={{fontSize:12, marginBottom:8}}>{t.category}</div>
              <div className="muted" style={{fontSize:12, marginBottom:8}}>{t.description}</div>
              <div className="muted" style={{fontSize:11, marginBottom:12}}>{t.licence}</div>
              <button className="btn btn-primary" onClick={() => applyTemplate(t)} disabled={!selectedProject || busyTemplate === t.id}>
                {busyTemplate === t.id ? 'Applying...' : 'Apply to project'}
              </button>
            </div>
          ))}
        </div>
        {items.length === 0 && <div className="muted">No templates match this search.</div>}
      </div>
    </div>
  )
}
