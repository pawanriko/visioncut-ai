import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { TEMPLATES, TEMPLATE_CATEGORIES } from '../assets/templates'

export default function TemplatesPage() {
  const nav = useNavigate()
  const [q, setQ] = useState('')
  const [cat, setCat] = useState('All')
  const items = useMemo(() => TEMPLATES.filter(t => (cat==='All' || t.category===cat) && (t.name.toLowerCase().includes(q.toLowerCase()) || t.category.toLowerCase().includes(q.toLowerCase()))), [q,cat])

  return (
    <div className="app">
      <div className="topbar">
        <div className="topbar-left"><button className="btn btn-ghost" onClick={()=>nav('/')}>← Projects</button><div style={{fontWeight:600}}>Templates</div></div>
        <div className="topbar-right"></div>
      </div>
      <div className="page" style={{overflow:'auto'}}>
        <div className="page-header">
          <div>
            <h1 className="page-title">Templates</h1>
            <div className="muted" style={{marginTop:4}}>One click applies text/caption/transition/filter/motion look to your current project (apply from inside the editor).</div>
          </div>
          <div className="row">
            <input placeholder="Search templates" value={q} onChange={e=>setQ(e.target.value)} />
            <select value={cat} onChange={e=>setCat(e.target.value)}>
              {TEMPLATE_CATEGORIES.map(c=><option key={c} value={c}>{c}</option>)}
            </select>
          </div>
        </div>
        <div className="grid">
          {items.map(t => (
            <div key={t.id} className="card" style={{padding:16}}>
              <div className="thumb" style={{marginBottom:12, borderRadius:6, border:'1px solid #2a2a2a'}}>{t.name}</div>
              <div style={{fontWeight:600, marginBottom:4}}>{t.name}</div>
              <div className="muted" style={{fontSize:12, marginBottom:8}}>{t.category}</div>
              <div className="muted" style={{fontSize:12, marginBottom:8}}>{t.description}</div>
              <div className="muted" style={{fontSize:11}}>{t.licence}</div>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
