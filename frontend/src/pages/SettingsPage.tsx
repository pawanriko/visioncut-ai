import { useEffect, useState } from 'react'
import { api } from '../api/client'
import { useAuthStore } from '../store/auth'

type KeyRow = {
  id: number; provider: string; label: string; masked_key: string; has_key: boolean;
  base_url: string; model_name: string; is_active: boolean; updated_at: string;
}

const PROVIDERS = [
  { id: 'openrouter', name: 'OpenRouter', note: 'Default provider for viral-moment scoring models.' },
  { id: 'gemini', name: 'Gemini', note: 'Free-tier capable models for captions + scoring.' },
  { id: 'openai', name: 'OpenAI', note: 'Transcription / captions (gpt-4o-mini-transcribe recommended) and text-to-speech voiceover.' },
  { id: 'elevenlabs', name: 'ElevenLabs', note: 'Voiceover generation (text-to-speech).' },
  { id: 'removebg', name: 'remove.bg', note: 'Background removal for images (Media → BG button).' },
  { id: 'custom', name: 'Custom provider', note: 'Any provider. Also usable for v2 generation APIs.' },
]

export default function SettingsPage() {
  const { user, fetchSession } = useAuthStore()
  const [keys, setKeys] = useState<KeyRow[]>([])
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState('')
  const [defaults, setDefaults] = useState({ transcription_provider:'', transcription_model:'', scoring_provider:'', scoring_model:'' })
  const [form, setForm] = useState<Record<string, any>>({
    openrouter: { api_key:'', model_name:'' },
    gemini: { api_key:'', model_name:'' },
    openai: { api_key:'', model_name:'' },
    elevenlabs: { api_key:'', model_name:'' },
    removebg: { api_key:'', model_name:'' },
    custom: { api_key:'', model_name:'', base_url:'', label:'default' },
  })
  const [yt, setYt] = useState<{configured:boolean; connected:boolean; channel:any}>({configured:false, connected:false, channel:null})

  async function load() {
    const [k, s, y] = await Promise.all([
      api<{keys: KeyRow[]}>('/api/accounts/keys/'),
      api<{authenticated:boolean; user:any}>('/api/accounts/session/'),
      api<{configured:boolean; connected:boolean; channel:any}>('/api/publishing/youtube/status/').catch(()=>({configured:false,connected:false,channel:null})),
    ])
    setKeys(k.keys)
    if (s.user?.defaults) setDefaults(s.user.defaults)
    setYt(y)
  }
  useEffect(()=>{ load().catch(e=>setErr(e.message)) }, [])

  function getKey(provider:string) { return keys.find(k=>k.provider===provider && (provider!=='custom' || k.label===(form.custom.label||'default'))) }

  async function saveKey(provider:string) {
    setBusy(provider); setErr(''); setMsg('')
    try {
      const f = form[provider]
      await api('/api/accounts/keys/', { method:'POST', body: JSON.stringify({ provider, ...f }) })
      setForm((p:any)=>({ ...p, [provider]: { ...p[provider], api_key:'' } }))
      setMsg(`${provider} key saved.`)
      await load()
    } catch(e:any){ setErr(e.message) } finally { setBusy('') }
  }

  async function testKey(provider:string) {
    setBusy('test-'+provider); setErr(''); setMsg('')
    try {
      const k = getKey(provider)
      if (!k) { setErr('Save a key first.'); return }
      const res = await api<{ok:boolean; message:string}>(`/api/accounts/keys/${k.id}/test/`, { method:'POST' })
      setMsg(res.message)
    } catch(e:any){ setErr(e.data?.message || e.message) } finally { setBusy('') }
  }

  async function deleteKey(provider:string) {
    const k = getKey(provider); if(!k) return
    if(!confirm('Delete this saved key?')) return
    setBusy('del-'+provider); setErr(''); setMsg('')
    try { await api(`/api/accounts/keys/${k.id}/`, { method:'DELETE' }); setMsg('Key deleted.'); await load() }
    catch(e:any){ setErr(e.message) } finally { setBusy('') }
  }

  async function saveDefaults() {
    setBusy('defaults'); setErr(''); setMsg('')
    try {
      await api('/api/accounts/profile/', { method:'POST', body: JSON.stringify({ defaults }) })
      setMsg('Defaults saved.')
      await fetchSession()
    } catch(e:any){ setErr(e.message) } finally { setBusy('') }
  }

  async function connectYoutube() {
    setErr(''); setMsg('')
    try {
      const res = await api<{auth_url:string}>('/api/publishing/youtube/connect/')
      window.location.href = res.auth_url
    } catch(e:any){ setErr(e.message) }
  }

  return (
    <div className="app">
      <div className="topbar">
        <div className="topbar-left"><a href="/" className="btn btn-ghost">← Projects</a><div style={{fontWeight:600}}>Settings</div></div>
        <div className="topbar-right"><span className="muted">{user?.username}</span></div>
      </div>
      <div className="page" style={{overflow:'auto', maxWidth:980}}>
        <h1 className="page-title" style={{marginBottom:8}}>Settings</h1>
        <p className="muted" style={{marginBottom:24}}>AI keys are stored encrypted per account, shown only masked, and used only for your jobs. Never shared. Manual editing, templates, and export still work without keys.</p>
        {msg && <div className="notice ok" style={{marginBottom:16}}>{msg}</div>}
        {err && <div className="notice error" style={{marginBottom:16}}>{err}</div>}

        <div className="card" style={{padding:20, marginBottom:24}}>
          <div className="section-title">AI Keys (BYOK)</div>
          <div className="stack">
            {PROVIDERS.map(p => {
              const existing = getKey(p.id)
              const f = form[p.id]
              return (
                <div key={p.id} className="card" style={{padding:16, background:'var(--panel-raised)'}}>
                  <div className="row" style={{justifyContent:'space-between', marginBottom:8}}>
                    <div>
                      <div style={{fontWeight:600, fontSize:14}}>{p.name}</div>
                      <div className="muted" style={{fontSize:12}}>{p.note}</div>
                    </div>
                    <div className="row">
                      {existing?.has_key && <span className="badge">Saved {existing.masked_key}</span>}
                      {existing?.has_key && <button className="btn btn-secondary" onClick={()=>testKey(p.id)} disabled={busy==='test-'+p.id}>{busy==='test-'+p.id?'Testing…':'Test connection'}</button>}
                      {existing?.has_key && <button className="btn btn-ghost" onClick={()=>deleteKey(p.id)} disabled={busy==='del-'+p.id}>Delete</button>}
                    </div>
                  </div>
                  <div className="row" style={{gap:12, flexWrap:'wrap'}}>
                    <div className="field" style={{flex:1, minWidth:220, marginBottom:0}}>
                      <label>API key {existing?.has_key ? '(enter to replace)' : ''}</label>
                      <input type="password" value={f.api_key} onChange={e=>setForm({...form, [p.id]:{...f, api_key:e.target.value}})} placeholder={existing?.has_key ? '•••••••• (saved)' : 'Paste your API key'} />
                    </div>
                    <div className="field" style={{width:220, marginBottom:0}}>
                      <label>Default model (optional)</label>
                      <input value={f.model_name} onChange={e=>setForm({...form, [p.id]:{...f, model_name:e.target.value}})} placeholder={p.id==='openai'?'gpt-4o-mini-transcribe':p.id==='gemini'?'gemini-flash-latest':p.id==='elevenlabs'?'eleven_multilingual_v2':p.id==='openrouter'?'meta/muse-ember-1.1:free':'model name'} />
                    </div>
                    {p.id==='custom' && (
                      <div className="field" style={{flex:1, minWidth:220, marginBottom:0}}>
                        <label>Base URL</label>
                        <input value={f.base_url} onChange={e=>setForm({...form, custom:{...f, base_url:e.target.value}})} placeholder="https://api.example.com/v1" />
                      </div>
                    )}
                    <div style={{alignSelf:'end'}}>
                      <button className="btn btn-primary" onClick={()=>saveKey(p.id)} disabled={busy===p.id || !f.api_key}>{busy===p.id?'Saving…':'Save key'}</button>
                    </div>
                  </div>
                </div>
              )
            })}
          </div>
          <div className="divider" />
          <div className="section-title">Default providers</div>
          <div className="row" style={{gap:16, flexWrap:'wrap'}}>
            <div className="field" style={{minWidth:220}}>
              <label>Transcription provider</label>
              <select value={defaults.transcription_provider} onChange={e=>setDefaults({...defaults, transcription_provider:e.target.value})}>
                <option value="">(choose)</option>
                <option value="openai">OpenAI</option>
                <option value="gemini">Gemini</option>
                <option value="openrouter">OpenRouter</option>
                <option value="custom">Custom</option>
              </select>
            </div>
            <div className="field" style={{minWidth:220}}>
              <label>Transcription model</label>
              <input value={defaults.transcription_model} onChange={e=>setDefaults({...defaults, transcription_model:e.target.value})} placeholder="e.g. gpt-4o-mini-transcribe" />
            </div>
            <div className="field" style={{minWidth:220}}>
              <label>Scoring provider</label>
              <select value={defaults.scoring_provider} onChange={e=>setDefaults({...defaults, scoring_provider:e.target.value})}>
                <option value="">(choose)</option>
                <option value="gemini">Gemini</option>
                <option value="openrouter">OpenRouter</option>
                <option value="openai">OpenAI</option>
                <option value="custom">Custom</option>
              </select>
            </div>
            <div className="field" style={{minWidth:220}}>
              <label>Scoring model</label>
              <input value={defaults.scoring_model} onChange={e=>setDefaults({...defaults, scoring_model:e.target.value})} placeholder="e.g. gemini-flash-latest" />
            </div>
            <div style={{alignSelf:'end', marginBottom:16}}>
              <button className="btn btn-secondary" onClick={saveDefaults} disabled={busy==='defaults'}>{busy==='defaults'?'Saving…':'Save defaults'}</button>
            </div>
          </div>
        </div>

        <div className="card" style={{padding:20}}>
          <div className="section-title">Publishing connections</div>
          <div className="row" style={{justifyContent:'space-between'}}>
            <div>
              <div style={{fontWeight:600}}>YouTube</div>
              <div className="muted" style={{fontSize:12}}>
                {yt.connected ? `Connected${yt.channel ? `: ${yt.channel.title}` : ''}` : (yt.configured ? 'Not connected. Connect to publish videos to your channel.' : 'Server OAuth not configured (set YOUTUBE_CLIENT_ID/SECRET in env).')}
              </div>
            </div>
            <button className="btn btn-secondary" onClick={connectYoutube} disabled={!yt.configured}>{yt.connected ? 'Reconnect' : 'Connect YouTube'}</button>
          </div>
        </div>
      </div>
    </div>
  )
}
