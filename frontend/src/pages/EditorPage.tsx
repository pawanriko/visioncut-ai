import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useEditorStore } from '../editor/store'
import { formatTimecode } from '../lib/time'
import type { Clip } from '../editor/types'
import { uid, normalizeClip, cloneEdl } from '../editor/utils'
import { api, apiUrl } from '../api/client'
import { TEMPLATES } from '../assets/templates'
import { drawClipToCanvas } from '../editor/render'
import { sourceTimeAt, speedCurveAt, clipTransformAt } from '../editor/renderUtils'
import { synthSfx, SFX_LIST, type SfxName } from '../editor/sfx'
import { removeBgFromSource } from '../editor/bgremove'

const SIDEBAR = [
  { id:'media', label:'Media', icon:'▦' },
  { id:'text', label:'Text', icon:'T' },
  { id:'captions', label:'Captions', icon:'CC' },
  { id:'stickers', label:'Stickers', icon:'◔' },
  { id:'transitions', label:'Transitions', icon:'◫' },
  { id:'filters', label:'Filters', icon:'◑' },
  { id:'vfx', label:'VFX', icon:'✨' },
  { id:'effects', label:'Effects', icon:'✦' },
  { id:'audio', label:'Audio', icon:'♫' },
  { id:'templates', label:'Templates', icon:'▣' },
  { id:'aiTools', label:'AI Tools', icon:'⚡' },
  { id:'settings', label:'Settings', icon:'⚙' },
]

export default function EditorPage() {
  const { projectId } = useParams()
  const nav = useNavigate()
  const {
    edl, loadProject, panel, setPanel, playhead, setPlayhead, playing, setPlaying,
    zoom, setZoom, selectedClipId, selectClip, saveStatus, renameProject,
    updateClip, addAsset, addClip, deleteSelected, splitAtPlayhead, duplicateSelected,
    addTextClip, undo, redo, applyEdl
  } = useEditorStore()
  const [err, setErr] = useState('')
  const [loading, setLoading] = useState(true)
  const [drag, setDrag] = useState<{clipId:string; mode:'move'|'trimStart'|'trimEnd'; startX:number; origStart:number; origEnd:number; origSourceStart:number} | null>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const scopeRef = useRef<HTMLCanvasElement>(null)
  const pinRef = useRef<HTMLDivElement>(null)
  const seekRef = useRef<HTMLInputElement>(null)
  const timecodeRef = useRef<HTMLSpanElement>(null)
  const playingRef = useRef(false)
  const mediaCache = useRef<Map<string, HTMLVideoElement | HTMLImageElement>>(new Map())
  const waveformCache = useRef<Map<string, number[]>>(new Map())
  const thumbCache = useRef<Map<string, string>>(new Map())
  const [snapOn, setSnapOn] = useState(true)
  const [tracking, setTracking] = useState<{ followerId: string; videoClipId: string } | null>(null)
  const [bgBusy, setBgBusy] = useState(false)
  const [bgMsg, setBgMsg] = useState('')
  const [trackMsg, setTrackMsg] = useState('')
  const [showScopes, setShowScopes] = useState(false)
  const [shuttle, setShuttle] = useState(0)
  const [showShortcuts, setShowShortcuts] = useState(false)
  const [thumbTick, setThumbTick] = useState(0)
  const [, setWaveTick] = useState(0)

  useEffect(() => {
    if (!projectId) return
    setLoading(true)
    Promise.all([
      loadProject(projectId),
      api<{assets:any[]}>(`/api/projects/assets/?project_id=${projectId}`).then(r => {
        const st = useEditorStore.getState()
        const assets = r.assets.map((a:any)=>({id:a.id,type:a.type,name:a.name,url:apiUrl(a.url||''),storage_key:a.storage_key,duration_seconds:a.duration_seconds,width:a.width,height:a.height}))
        const edl2 = { ...st.edl, assets }
        const byId = new Map(assets.map((a:any)=>[a.id,a]))
        const byKey = new Map(assets.map((a:any)=>[a.storage_key,a]))
        for (const t of edl2.tracks) for (const c of t.clips) { const a:any = (c.assetId && byId.get(c.assetId)) || (c.storageKey && byKey.get(c.storageKey)); if (a) c.src = a.url }
        useEditorStore.setState({ edl: edl2 })
      }).catch(()=>{})
    ]).catch((e:any)=>setErr(e.message)).finally(()=>setLoading(false))
  }, [projectId, loadProject])

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      const tag = (e.target as HTMLElement)?.tagName?.toLowerCase()
      if (tag === 'input' || tag === 'textarea' || (e.target as HTMLElement)?.isContentEditable) return
      if (e.code === 'Space') { e.preventDefault(); setPlaying(!useEditorStore.getState().playing) }
      if (e.key.toLowerCase() === 's' && !e.ctrlKey && !e.metaKey) { e.preventDefault(); splitAtPlayhead() }
      if (e.key === 'Delete' || e.key === 'Backspace') { e.preventDefault(); deleteSelected() }
      if (e.key.toLowerCase() === 'z' && (e.ctrlKey || e.metaKey) && !e.shiftKey) { e.preventDefault(); undo() }
      if (e.key.toLowerCase() === 'z' && (e.ctrlKey || e.metaKey) && e.shiftKey) { e.preventDefault(); redo() }
      if (e.key.toLowerCase() === 'd' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); duplicateSelected() }
      if (e.key === 'ArrowLeft') { e.preventDefault(); setPlayhead(useEditorStore.getState().playhead - 1/30) }
      if (e.key === 'ArrowRight') { e.preventDefault(); setPlayhead(useEditorStore.getState().playhead + 1/30) }
      if (e.key.toLowerCase() === 'j') { setShuttle(-2); setPlaying(true) }
      if (e.key.toLowerCase() === 'k') { setShuttle(0); setPlaying(false) }
      if (e.key.toLowerCase() === 'l') { setShuttle(2); setPlaying(true) }
      if (e.key.toLowerCase() === 'm') { addMarkerAtPlayhead() }
      if (e.key.toLowerCase() === 'i') { trimSelectedToPlayhead('in') }
      if (e.key.toLowerCase() === 'o') { trimSelectedToPlayhead('out') }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [setPlaying, splitAtPlayhead, deleteSelected, undo, redo, duplicateSelected, setPlayhead])

  // Imperative preview draw (shared by the React effect when paused/seeking
  // and by the playback rAF loop when playing — the loop must not trigger a
  // full React re-render per frame, which made the playhead pin laggy).
  function drawPreviewAt(t: number) {
    const canvas = canvasRef.current
    if (!canvas) return
    const edlNow = useEditorStore.getState().edl
    const w = edlNow.width || 1920
    const h = edlNow.height || 1080
    if (canvas.width !== w) canvas.width = w
    if (canvas.height !== h) canvas.height = h
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    ctx.fillStyle = '#000'
    ctx.fillRect(0, 0, w, h)
    const hiddenIds = new Set(edlNow.tracks.filter(tr => tr.hidden).map(tr => tr.id))
    const clips = edlNow.tracks.flatMap(tr => tr.clips.map(c => ({ ...c, trackKind: tr.kind } as any)))
    const rank = new Map(edlNow.tracks.map((tr, i) => [tr.id, edlNow.tracks.length - i]))
    const ordered = clips.filter(c => t >= c.start && t < c.end && !hiddenIds.has(c.track)).sort((a: any, b: any) => (rank.get(a.track) || 0) - (rank.get(b.track) || 0))
    for (const c of ordered) {
      const local = t - c.start
      if (c.type === 'video') {
        const el = mediaCache.current.get(c.id) as HTMLVideoElement | undefined
        if (el) {
          const srcTime = sourceTimeAt(c, local)
          if (Math.abs(el.currentTime - srcTime) > 0.25) { try { el.currentTime = Math.max(0, srcTime) } catch {} }
          if (playingRef.current) { el.play().catch(() => {}) } else { el.pause() }
          drawClipToCanvas(ctx, c, el, w, h, local, { backgroundMode: edlNow.backgroundMode || 'black' })
        }
      } else if (c.type === 'image') {
        const el = mediaCache.current.get(c.id) as HTMLImageElement | undefined
        drawClipToCanvas(ctx, c, el || null, w, h, local, { backgroundMode: edlNow.backgroundMode || 'black' })
      } else if (c.type === 'effect') {
        drawClipToCanvas(ctx, c, null, w, h, local)
      } else if (c.type === 'text' || c.type === 'caption' || c.type === 'sticker') {
        const scaled = { ...c, fontSize: (c.fontSize || 48) }
        drawClipToCanvas(ctx, scaled, null, w, h, local)
      }
    }
    for (const c of edlNow.tracks.flatMap(tr => tr.clips)) {
      if (c.type === 'video') {
        const el = mediaCache.current.get(c.id) as HTMLVideoElement | undefined
        if (el && !(t >= c.start && t < c.end)) { try { el.pause() } catch {} }
      }
    }
  }

  useEffect(() => {
    if (!playing) { playingRef.current = false; return }
    playingRef.current = true
    let raf = 0
    let last = performance.now()
    let cur = useEditorStore.getState().playhead
    let written = cur
    const syncDom = (t: number) => {
      const st = useEditorStore.getState()
      if (pinRef.current) pinRef.current.style.left = `${140 + t * st.zoom}px`
      if (seekRef.current) seekRef.current.value = String(t)
      if (timecodeRef.current) timecodeRef.current.textContent = `${formatTimecode(t)} / ${formatTimecode(st.edl.duration_seconds || 0)}`
    }
    const tick = (now: number) => {
      const dt = (now - last) / 1000
      last = now
      const st = useEditorStore.getState()
      if (st.playhead !== written) cur = st.playhead // external seek while playing
      const rate = shuttle || 1
      cur += dt * rate
      const dur = st.edl.duration_seconds || 0
      if (rate < 0 && cur <= 0) { cur = 0; syncDom(cur); drawPreviewAt(cur); written = 0; setPlayhead(0); setPlaying(false); setShuttle(0); return }
      if (dur > 0 && cur >= dur) { cur = dur; syncDom(cur); drawPreviewAt(cur); written = dur; setPlayhead(dur); setPlaying(false); setShuttle(0); return }
      cur = Math.max(0, cur)
      syncDom(cur)
      drawPreviewAt(cur)
      raf = requestAnimationFrame(tick)
    }
    syncDom(cur)
    raf = requestAnimationFrame(tick)
    return () => {
      cancelAnimationFrame(raf)
      playingRef.current = false
      written = cur
      setPlayhead(cur)
    }
  }, [playing, shuttle, setPlayhead, setPlaying])

  // Live RGB histogram scopes (DaVinci-style), sampled from the preview canvas.
  useEffect(() => {
    if (!showScopes) return
    const drawScopes = () => {
      const src = canvasRef.current, sc = scopeRef.current
      if (!src || !sc || !src.width) return
      const c2 = sc.getContext('2d')
      if (!c2) return
      const tmp = document.createElement('canvas'); tmp.width = 160; tmp.height = 90
      const tctx = tmp.getContext('2d', { willReadFrequently: true })
      if (!tctx) return
      tctx.drawImage(src, 0, 0, 160, 90)
      let data: Uint8ClampedArray
      try { data = tctx.getImageData(0, 0, 160, 90).data } catch { return }
      const bins: number[][] = [new Array(48).fill(0), new Array(48).fill(0), new Array(48).fill(0)]
      for (let i = 0; i < data.length; i += 16) {
        bins[0][data[i] >> 3]++; bins[1][data[i + 1] >> 3]++; bins[2][data[i + 2] >> 3]++
      }
      const W = sc.width, H = sc.height
      c2.fillStyle = 'rgba(12,12,12,0.9)'; c2.fillRect(0, 0, W, H)
      const colors = ['rgba(255,90,90,0.75)', 'rgba(90,255,130,0.55)', 'rgba(90,150,255,0.55)']
      const labels = ['R', 'G', 'B']
      const bh = (H - 18) / 3, bw = W / 48
      bins.forEach((arr, ch) => {
        const max = Math.max(1, ...arr)
        c2.fillStyle = colors[ch]
        const yBase = 10 + ch * bh
        arr.forEach((v, i) => {
          const hgt = (v / max) * (bh - 4)
          c2.fillRect(i * bw, yBase + (bh - 4) - hgt, Math.max(1, bw - 0.5), hgt)
        })
        c2.fillStyle = '#d4d4d4'; c2.font = 'bold 9px Inter, sans-serif'
        c2.fillText(labels[ch], 4, yBase + 9)
      })
    }
    drawScopes()
    const id = setInterval(drawScopes, 450)
    return () => clearInterval(id)
  }, [showScopes, playhead, playing, edl])

  useEffect(() => {
    const clips = edl.tracks.flatMap(t => t.clips)
    for (const c of clips) {
      if (!c.src) continue
      if (mediaCache.current.has(c.id)) continue
      if (c.type === 'video' || c.type === 'audio') {
        const v = document.createElement('video')
        v.src = c.src
        v.preload = 'auto'
        v.crossOrigin = 'anonymous'
        v.muted = c.type === 'video' ? true : false
        mediaCache.current.set(c.id, v)
        if (c.type === 'video' && !thumbCache.current.has(c.assetId || c.id)) {
          captureThumb(c.src).then(url => { if(url){ thumbCache.current.set(c.assetId || c.id, url); setThumbTick(x=>x+1) } }).catch(()=>{})
        }
        if ((c.type === 'audio') && !waveformCache.current.has(c.assetId || c.id)) {
          buildWaveform(c.src).then(w => { if(w.length){ waveformCache.current.set(c.assetId || c.id, w); setWaveTick(x=>x+1) } }).catch(()=>{})
        }
      } else if (c.type === 'image') {
        const img = new Image(); img.crossOrigin='anonymous'; img.src = c.src
        mediaCache.current.set(c.id, img)
      }
    }
  }, [edl])

  useEffect(() => {
    // While playing, the imperative rAF loop owns the canvas + pin (no
    // per-frame React re-render). This path handles pause/seek/edits.
    if (playingRef.current) return
    drawPreviewAt(playhead)
  }, [edl, playhead, playing, thumbTick])

  // Pin position while paused/seeking (imperative loop drives it during play).
  useEffect(() => {
    if (playingRef.current) return
    if (pinRef.current) pinRef.current.style.left = `${140 + playhead * zoom}px`
  }, [playhead, zoom])

  useEffect(() => {
    const mutedIds = new Set(edl.tracks.filter(tr => tr.muted).map(tr => tr.id))
    const soloIds = new Set(edl.tracks.filter(tr => tr.kind === 'audio' && tr.solo).map(tr => tr.id))
    for (const c of edl.tracks.flatMap(tr=>tr.clips)) {
      if (c.type !== 'audio') continue
      const el = mediaCache.current.get(c.id) as HTMLVideoElement | undefined
      if (!el) continue
      if (mutedIds.has(c.track) || (soloIds.size > 0 && !soloIds.has(c.track))) { try { el.pause() } catch {} continue }
      const t = playhead
      if (t >= c.start && t < c.end) {
        const speed = c.speed && c.speed > 0 ? c.speed : 1
        const srcTime = sourceTimeAt(c, t - c.start)
        if (Math.abs(el.currentTime - srcTime) > 0.25) { try { el.currentTime = Math.max(0, srcTime) } catch {} }
        const localT = t - c.start
        const fadeMul = Math.min(
          (c.fadeIn ?? 0) > 0 ? localT / (c.fadeIn as number) : 1,
          (c.fadeOut ?? 0) > 0 ? (c.end - t) / (c.fadeOut as number) : 1,
        )
        el.volume = Math.max(0, Math.min(1, (c.volume ?? 1) * Math.max(0, Math.min(1, fadeMul))))
        el.playbackRate = speed * speedCurveAt(c, (t - c.start) / Math.max(0.001, c.end - c.start))
        if (playing) el.play().catch(()=>{}); else el.pause()
      } else { try { el.pause() } catch {} }
    }
  }, [edl, playhead, playing])

  const selectedClip = useMemo(() => {
    for (const t of edl.tracks) for (const c of t.clips) if (c.id === selectedClipId) return c
    return null
  }, [edl, selectedClipId])

  function onTimelineClick(e: React.MouseEvent<HTMLDivElement>) {
    const rect = (e.currentTarget as HTMLDivElement).getBoundingClientRect()
    const x = e.clientX - rect.left - 140
    const t = Math.max(0, x / zoom)
    setPlayhead(t)
  }

  function startDragClip(e: React.MouseEvent, clip: Clip, mode:'move'|'trimStart'|'trimEnd') {
    e.stopPropagation()
    selectClip(clip.id)
    setDrag({ clipId: clip.id, mode, startX: e.clientX, origStart: clip.start, origEnd: clip.end, origSourceStart: clip.sourceStart || 0 })
  }
  useEffect(() => {
    function move(e: MouseEvent) {
      if (!drag) return
      const dx = e.clientX - drag.startX
      const dt = dx / zoom
      const edlNow = useEditorStore.getState().edl
      const clip = edlNow.tracks.flatMap(t=>t.clips).find(c=>c.id===drag.clipId)
      if (!clip) return
      const snapToTargets = (val: number) => {
        if (!snapOn) return snap(val)
        const targets = [useEditorStore.getState().playhead]
        for (const t of edlNow.tracks) for (const c of t.clips) { if (c.id !== clip.id) { targets.push(c.start, c.end) } }
        let best = snap(val)
        for (const tg of targets) { if (Math.abs(tg - val) <= 0.2) { best = Math.round(tg * 100) / 100; break } }
        return best
      }
      if (drag.mode === 'move') {
        const newStart = Math.max(0, snapToTargets(drag.origStart + dt))
        const dur = drag.origEnd - drag.origStart
        // Dragging vertically onto another track moves the clip there
        // (CapCut-style track stacking), keeping the horizontal position.
        const rows = [...document.querySelectorAll('.track-row')]
        const row = rows.find(r => { const rc = r.getBoundingClientRect(); return e.clientY >= rc.top && e.clientY <= rc.bottom })
        const targetId = row?.getAttribute('data-track-id') || undefined
        const targetTrack = targetId ? edlNow.tracks.find(t => t.id === targetId) : undefined
        const clipIsAudio = clip.type === 'audio'
        if (targetId && targetId !== clip.track && targetTrack && ((targetTrack.kind === 'audio') === clipIsAudio)) {
          const next = cloneEdl(edlNow)
          const srcTrack = next.tracks.find(t => t.id === clip.track)
          const dstTrack = next.tracks.find(t => t.id === targetId)
          if (srcTrack && dstTrack) {
            const idx = srcTrack.clips.findIndex(c => c.id === clip.id)
            if (idx >= 0) {
              const [moved] = srcTrack.clips.splice(idx, 1)
              moved.track = targetId
              moved.start = newStart
              moved.end = newStart + dur
              dstTrack.clips.push(moved)
              dstTrack.clips.sort((a, b) => a.start - b.start)
              useEditorStore.getState().applyEdl(next)
              return
            }
          }
        }
        updateClip(drag.clipId, { start: newStart, end: newStart + dur })
      } else if (drag.mode === 'trimStart') {
        const newStart = Math.min(drag.origEnd - 0.2, Math.max(0, snapToTargets(drag.origStart + dt)))
        const delta = newStart - drag.origStart
        const speed = clip.speed || 1
        updateClip(drag.clipId, { start: newStart, sourceStart: Math.max(0, drag.origSourceStart + delta * speed) })
      } else if (drag.mode === 'trimEnd') {
        const newEnd = Math.max(drag.origStart + 0.2, snapToTargets(drag.origEnd + dt))
        updateClip(drag.clipId, { end: newEnd })
      }
    }
    function up() { setDrag(null) }
    if (drag) { window.addEventListener('mousemove', move); window.addEventListener('mouseup', up) }
    return () => { window.removeEventListener('mousemove', move); window.removeEventListener('mouseup', up) }
  }, [drag, zoom, updateClip, snapOn])

  function snap(t:number) { return Math.round(t*10)/10 }

  async function handleUpload(file: File, kind: 'video'|'image'|'audio', forceTrack?: string, atPlayhead = false) {
    try {
      setErr('')
      const up = await api<any>('/api/projects/upload-url/', { method:'POST', body: JSON.stringify({ filename: file.name, content_type: file.type || 'application/octet-stream', size_bytes: file.size, kind }) })
      if (up.upload_url.startsWith('/api/projects/local-upload/')) {
        const csrf = await (await fetch(apiUrl('/api/accounts/csrf/'),{credentials:'include'})).json()
        const res = await fetch(apiUrl(up.upload_url), { method:'PUT', headers: { 'Content-Type': file.type || 'application/octet-stream', 'X-CSRFToken': csrf.csrfToken }, credentials:'include', body: file })
        if (!res.ok) throw new Error('Upload failed')
      } else {
        const res = await fetch(up.upload_url, { method:'PUT', headers: { 'Content-Type': file.type || 'application/octet-stream' }, body: file })
        if (!res.ok) throw new Error('Upload failed')
      }
      const meta = await probeMedia(file, kind)
      const assetRes = await api<{asset:any}>('/api/projects/assets/', { method:'POST', body: JSON.stringify({
        project_id: projectId, type: kind, name: file.name, storage_key: up.storage_key, content_type: file.type, size_bytes: file.size,
        duration_seconds: meta.duration || 0, width: meta.width || 0, height: meta.height || 0, source: 'upload'
      }) })
      const a = assetRes.asset
      addAsset({ id:a.id, type:a.type, name:a.name, url:a.url, storage_key:a.storage_key, duration_seconds:a.duration_seconds, width:a.width, height:a.height })
      const trackId = forceTrack || (kind === 'audio' ? 'A1' : 'V1')
      const start = atPlayhead ? playhead : (useEditorStore.getState().edl.duration_seconds || 0)
      const dur = kind === 'image' ? 5 : Math.max(1, meta.duration || 5)
      addClip(trackId, normalizeClip({ id: uid('clip'), type: kind, track: trackId, name: file.name, start, end: start + dur, sourceStart: 0, sourceEnd: dur, assetId: a.id, storageKey: a.storage_key, src: a.url, x:0,y:0,scale:1,opacity:1,rotation:0,speed:1,volume:1 }, trackId))
    } catch (e:any) { setErr(e.message || 'Upload failed') }
  }

  async function autoCaptionsFromVideo(): Promise<number> {
    const selAssetId = selectedClip?.type === 'video' ? (selectedClip as any).assetId : null
    const asset = edl.assets.find(a => a.type === 'video')
    const assetId = selAssetId || asset?.id
    if (!assetId) throw new Error('No video in this project yet — upload or import a video first.')
    const res = await api<{ captions: { start: number; end: number; text: string }[] }>('/api/ai/captions/', {
      method: 'POST',
      body: JSON.stringify({ project_id: projectId, asset_id: assetId }),
    })
    for (const line of res.captions) {
      addClip('V2', normalizeClip({ id: uid('cap'), type: 'caption', track: 'V2', name: 'Caption', start: line.start, end: line.end, text: line.text, fontFamily: 'Inter', fontSize: 42, color: '#ffffff', background: 'rgba(0,0,0,0.65)', x: 0, y: 300, scale: 1, opacity: 1, rotation: 0, speed: 1, volume: 1 }, 'V2'))
    }
    return res.captions.length
  }

  async function removeBgForAsset(asset: any) {
    const res = await api<{ asset: any }>(`/api/projects/assets/${asset.id}/remove-bg/`, { method: 'POST' })
    const a = res.asset
    addAsset({ id: a.id, type: a.type, name: a.name, url: a.url, storage_key: a.storage_key, duration_seconds: a.duration_seconds, width: a.width, height: a.height })
    const topId = edl.tracks.find(t => t.kind === 'video')?.id || 'V2'
    addClip(topId, normalizeClip({ id: uid('clip'), type: 'image', track: topId, name: a.name, start: playhead, end: playhead + 5, sourceStart: 0, sourceEnd: 5, assetId: a.id, storageKey: a.storage_key, src: a.url, x: 0, y: 0, scale: 1, opacity: 1, rotation: 0, speed: 1, volume: 1 }, topId))
  }

  async function removeBgOnDevice() {
    const clip = selectedClip as any
    if (!clip || (clip.type !== 'image' && clip.type !== 'video')) return
    setBgBusy(true); setBgMsg('')
    try {
      const el: any = mediaCache.current.get(clip.id)
      if (!el) throw new Error('Media not loaded yet — press Play once, then try again.')
      let w = 0, h = 0
      if (clip.type === 'video') { w = el.videoWidth || 0; h = el.videoHeight || 0 }
      else { w = el.naturalWidth || 0; h = el.naturalHeight || 0 }
      if (!w || !h) throw new Error('Media frame not ready yet — press Play once, then try again.')
      const blob = await removeBgFromSource(el, w, h)
      const stem = String(clip.name || 'clip').replace(/\.[^.]+$/, '')
      const file = new File([blob], `${stem} (no bg).png`, { type: 'image/png' })
      const topId = edl.tracks.find(t => t.kind === 'video')?.id || 'V2'
      await handleUpload(file, 'image', topId, true)
      setBgMsg('Background removed on-device — transparent PNG added at the playhead on the top track.')
    } catch (e: any) {
      setBgMsg(e.data?.error || e.message || 'On-device BG removal failed (first load needs internet for the model).')
    } finally { setBgBusy(false) }
  }

  async function generateSfx(name: SfxName) {
    try {
      setErr('')
      const blob = await synthSfx(name)
      const file = new File([blob], `${name}.wav`, { type: 'audio/wav' })
      await handleUpload(file, 'audio', 'A2', true)
    } catch (e: any) { setErr(e.message || 'Sound effect generation failed') }
  }

  function addAssetToTimeline(asset: any, trackId?: string, mode: 'append' | 'overlay' = 'append') {
    const kind = asset.type
    const topVideoTrackId = edl.tracks.find(t => t.kind === 'video')?.id || 'V1'
    const tId = trackId || (mode === 'overlay'
      ? (kind === 'audio' ? 'A1' : topVideoTrackId)
      : (kind === 'audio' ? 'A1' : 'V1'))
    const start = mode === 'overlay' ? playhead : (edl.duration_seconds || 0)
    const dur = kind === 'image' ? 5 : Math.max(1, asset.duration_seconds || 5)
    addClip(tId, normalizeClip({ id: uid('clip'), type: kind, track: tId, name: asset.name, start, end: start + dur, sourceStart: 0, sourceEnd: dur, assetId: asset.id, storageKey: asset.storage_key, src: asset.url, x:0,y:0,scale:1,opacity:1,rotation:0,speed:1,volume:1 }, tId))
  }

  function addTrack(kind: 'video' | 'audio') {
    const st = useEditorStore.getState()
    const next = cloneEdl(st.edl)
    const count = next.tracks.filter(t => t.kind === kind).length
    const track = { id: uid(kind === 'video' ? 'V' : 'A'), kind, label: kind === 'video' ? `Video ${count + 1} (overlay)` : `Audio ${count + 1}`, clips: [] as any[] }
    if (kind === 'video') {
      const idx = next.tracks.findIndex(t => t.kind === 'video')
      next.tracks.splice(idx < 0 ? 0 : idx, 0, track)
    } else {
      next.tracks.push(track)
    }
    st.applyEdl(next)
  }

  function deleteTrack(trackId: string) {
    const st = useEditorStore.getState()
    const next = cloneEdl(st.edl)
    next.tracks = next.tracks.filter(t => t.id !== trackId)
    st.applyEdl(next)
  }

  function toggleTrackFlag(trackId: string, key: 'muted' | 'solo' | 'hidden') {
    const st = useEditorStore.getState()
    const next = cloneEdl(st.edl)
    const track = next.tracks.find(t => t.id === trackId)
    if (!track) return
    ;(track as any)[key] = !(track as any)[key]
    st.applyEdl(next)
  }

  function addMarkerAtPlayhead() {
    const st = useEditorStore.getState()
    const t = Math.round(st.playhead * 100) / 100
    const markers = [...(st.edl.markers || []), { id: uid('mk'), t, color: '#22c55e', label: `Marker ${(st.edl.markers || []).length + 1}` }].sort((a, b) => a.t - b.t)
    st.applyEdl({ ...st.edl, markers })
  }

  function removeMarker(id: string) {
    const st = useEditorStore.getState()
    st.applyEdl({ ...st.edl, markers: (st.edl.markers || []).filter(m => m.id !== id) })
  }

  function trimSelectedToPlayhead(which: 'in' | 'out') {
    const st = useEditorStore.getState()
    const clip = st.edl.tracks.flatMap(t => t.clips).find(c => c.id === st.selectedClipId)
    if (!clip) return
    const ph = st.playhead
    if (which === 'in' && ph > clip.start + 0.1 && ph < clip.end - 0.2) {
      const speed = clip.speed || 1
      updateClip(clip.id, { start: Math.round(ph * 10) / 10, sourceStart: Math.max(0, (clip.sourceStart || 0) + (ph - clip.start) * speed) })
    } else if (which === 'out' && ph > clip.start + 0.2 && ph < clip.end - 0.05) {
      updateClip(clip.id, { end: Math.round(ph * 10) / 10 })
    }
  }

  function rippleDeleteSelected() {
    const st = useEditorStore.getState()
    const selId = st.selectedClipId
    if (!selId) return
    const next = cloneEdl(st.edl)
    for (const t of next.tracks) {
      const idx = t.clips.findIndex(c => c.id === selId)
      if (idx < 0) continue
      const [removed] = t.clips.splice(idx, 1)
      const dur = removed.end - removed.start
      for (const c of t.clips) {
        if (c.start >= removed.end - 0.001) { c.start = Math.max(0, c.start - dur); c.end = Math.max(c.start + 0.1, c.end - dur) }
      }
      break
    }
    selectClip(null)
    applyEdl(next)
  }

  function armTracking() {
    const st = useEditorStore.getState()
    const follower = st.edl.tracks.flatMap(t => t.clips).find(c => c.id === st.selectedClipId)
    if (!follower || !['text', 'caption', 'sticker', 'image'].includes(follower.type)) {
      setTrackMsg('Select a text, caption, sticker or image clip first — it will follow the tracked subject.')
      return
    }
    const video = st.edl.tracks.flatMap(t => t.clips).find(c => c.type === 'video' && st.playhead >= c.start && st.playhead < c.end)
    if (!video) {
      setTrackMsg('Move the playhead over a video clip first, then arm tracking.')
      return
    }
    setTracking({ followerId: follower.id, videoClipId: video.id })
    setTrackMsg('Now click the moving subject in the preview to start tracking.')
  }

  async function handleTrackClick(e: React.MouseEvent<HTMLDivElement>) {
    if (!tracking) return
    const canvas = canvasRef.current
    if (!canvas) return
    const rect = canvas.getBoundingClientRect()
    if (!rect.width || !rect.height) return
    const cx = ((e.clientX - rect.left) / rect.width) * canvas.width
    const cy = ((e.clientY - rect.top) / rect.height) * canvas.height
    const fx = cx - canvas.width / 2
    const fy = cy - canvas.height / 2
    const arm = tracking
    setTracking(null)
    await runMotionTracking(arm.followerId, arm.videoClipId, fx, fy)
  }

  async function runMotionTracking(followerId: string, videoClipId: string, fx: number, fy: number) {
    const st = useEditorStore.getState()
    const edlNow = st.edl
    const videoClip = edlNow.tracks.flatMap(t => t.clips).find(c => c.id === videoClipId) as any
    const follower = edlNow.tracks.flatMap(t => t.clips).find(c => c.id === followerId) as any
    const el = mediaCache.current.get(videoClipId) as HTMLVideoElement | undefined
    if (!videoClip || !follower || !el) { setTrackMsg('Tracking media is not ready yet — press Play once so the video loads, then try again.'); return }
    const tStart = Math.max(videoClip.start, follower.start, st.playhead)
    const tEnd = Math.min(videoClip.end, follower.end)
    if (tEnd <= tStart + 0.3) { setTrackMsg('Selected clip and video do not overlap long enough to track.'); return }
    const seekEl = (time: number) => new Promise<void>((resolve) => {
      let done = false
      const finish = () => { if (!done) { done = true; resolve() } }
      el.addEventListener('seeked', finish, { once: true })
      try { el.currentTime = Math.max(0, time) } catch { finish(); return }
      setTimeout(finish, 1200)
    })
    const W = 320, H = 180
    const tmp = document.createElement('canvas'); tmp.width = W; tmp.height = H
    const tctx = tmp.getContext('2d', { willReadFrequently: true })
    if (!tctx) { setTrackMsg('Tracking canvas unavailable in this browser.'); return }
    const grabGray = () => {
      tctx.drawImage(el, 0, 0, W, H)
      const d = tctx.getImageData(0, 0, W, H).data
      const gray = new Float32Array(W * H)
      for (let i = 0, p = 0; i < d.length; i += 4, p++) gray[p] = 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2]
      return gray
    }
    el.pause()
    try {
      await seekEl(sourceTimeAt(videoClip, tStart - videoClip.start))
      await new Promise(r => setTimeout(r, 120))
      const first = grabGray()
      const cw = Math.round((fx + canvasRef.current!.width / 2) / canvasRef.current!.width * W)
      const chh = Math.round((fy + canvasRef.current!.height / 2) / canvasRef.current!.height * H)
      const pw = 40, ph = 32
      const px0 = Math.max(0, Math.min(W - pw, cw - pw / 2)), py0 = Math.max(0, Math.min(H - ph, chh - ph / 2))
      const patch: number[] = []
      for (let y = 0; y < ph; y += 2) for (let x = 0; x < pw; x += 2) patch.push(first[(py0 + y) * W + (px0 + x)])
      const generated: any[] = []
      const totalSteps = Math.max(1, Math.floor((tEnd - tStart) / 0.2))
      let centerX = px0 + pw / 2, centerY = py0 + ph / 2
      for (let s = 0; s <= totalSteps; s++) {
        const absT = tStart + s * 0.2
        if (s > 0) await seekEl(sourceTimeAt(videoClip, absT - videoClip.start))
        const gray = s === 0 ? first : grabGray()
        let best = Infinity, bx = centerX, by = centerY
        const win = 42
        for (let cy = Math.max(ph / 2, centerY - win); cy <= Math.min(H - ph / 2, centerY + win); cy += 2) {
          for (let cx = Math.max(pw / 2, centerX - win); cx <= Math.min(W - pw / 2, centerX + win); cx += 2) {
            let sad = 0
            let idx = 0
            const x0 = Math.round(cx - pw / 2), y0 = Math.round(cy - ph / 2)
            for (let y = 0; y < ph; y += 2) {
              const rowBase = (y0 + y) * W + x0
              for (let x = 0; x < pw; x += 2) { sad += Math.abs(gray[rowBase + x] - patch[idx++]); if (sad >= best) break }
              if (sad >= best) break
            }
            if (sad < best) { best = sad; bx = cx; by = cy }
          }
        }
        centerX = bx; centerY = by
        const edx = (bx / W) * (canvasRef.current!.width) - canvasRef.current!.width / 2
        const edy = (by / H) * (canvasRef.current!.height) - canvasRef.current!.height / 2
        generated.push({ t: Math.round((absT - follower.start) * 100) / 100, x: Math.round(edx), y: Math.round(edy) })
        if (s % 5 === 0) setTrackMsg(`Tracking… ${Math.round((s / totalSteps) * 100)}%`)
      }
      const kept = (follower.keyframes || []).filter((k: any) => k.x == null && k.y == null)
      const merged = [...kept, ...generated].sort((a: any, b: any) => a.t - b.t)
      updateClip(followerId, { keyframes: merged })
      setTrackMsg(`Tracking complete — ${generated.length} position keyframes written to the selected clip. Press Play to preview the follow.`)
    } catch (err: any) {
      setTrackMsg(`Tracking failed: ${err?.message || 'unknown error'}`)
    } finally {
      try { el.currentTime = sourceTimeAt(videoClip, Math.max(0, useEditorStore.getState().playhead - videoClip.start)) } catch {}
      drawPreviewAt(useEditorStore.getState().playhead)
    }
  }

  function addKeyframe() {
    if (!selectedClip) return
    const local = Math.max(0, playhead - selectedClip.start)
    const kfs = (selectedClip.keyframes || []).filter(k => Math.abs(k.t - local) > 0.05)
    kfs.push({ t: local, x: selectedClip.x, y: selectedClip.y, scale: selectedClip.scale, opacity: selectedClip.opacity, rotation: selectedClip.rotation })
    kfs.sort((a,b)=>a.t-b.t)
    updateClip(selectedClip.id, { keyframes: kfs })
  }
  function clearKeyframes() { if (selectedClip) updateClip(selectedClip.id, { keyframes: [] }) }

  if (loading) return <div className="auth-page"><div className="muted">Loading editor...</div></div>

  return (
    <div className="app">
      <div className="topbar">
        <div className="topbar-left">
          <button className="btn btn-ghost" onClick={()=>nav('/')}>← Projects</button>
          <input className="project-name" value={edl.name} onChange={e=>renameProject(e.target.value)} />
          <button className="btn btn-ghost hide-sm" title="Undo (Ctrl+Z)" onClick={undo}>Undo</button>
          <button className="btn btn-ghost hide-sm" title="Redo (Ctrl+Y / Ctrl+Shift+Z)" onClick={redo}>Redo</button>
          <span className="save-status hide-sm">{saveStatus === 'saving' ? 'Saving...' : saveStatus === 'error' ? 'Save failed' : 'Saved'}</span>
        </div>
        <div className="topbar-right">
          <button className="btn btn-primary" onClick={()=>nav(`/autocut?projectId=${projectId}`)}><span className="lbl-full">AI Auto Cut</span><span className="lbl-short">Auto Cut</span></button>
          <button className="btn btn-primary" onClick={()=>nav(`/export/${projectId}`)}>Export</button>
          <button className="btn btn-primary" onClick={()=>nav(`/publish/${projectId}`)}>Publish</button>
          <button className="btn btn-ghost hide-sm" onClick={()=>nav('/settings')} title="Settings">Settings</button>
        </div>
      </div>
      {err && <div className="notice error" style={{margin:8}}>{err}</div>}
      <div className="main">
        <div className="workspace">
          <div className="sidebar">
            {SIDEBAR.map(item => (
              <button key={item.id} className={`sidebar-item ${panel===item.id?'active':''}`} onClick={()=>setPanel(item.id)}>
                <span className="sidebar-icon">{item.icon}</span>
                <span className="sidebar-label">{item.label}</span>
              </button>
            ))}
          </div>

          {panel && (
            <div className="panel-drawer">
              <div className="panel-header"><span>{SIDEBAR.find(s=>s.id===panel)?.label}</span><button className="btn btn-ghost" onClick={()=>setPanel('')}>×</button></div>
              <div className="panel-body">
                {panel === 'media' && <MediaPanel onUpload={handleUpload} assets={edl.assets} onAdd={(a: any)=>addAssetToTimeline(a)} onOverlay={(a: any)=>addAssetToTimeline(a, undefined, 'overlay')} onRemoveBg={removeBgForAsset} />}
                {panel === 'text' && <TextPanel onAdd={addTextClip} selected={selectedClip} onChange={updateClip} />}
                {panel === 'captions' && <CaptionsPanel edl={edl} onAddCaption={(t: string,s: number,e: number)=>{ addClip('V2', normalizeClip({id:uid('cap'),type:'caption',track:'V2',name:'Caption',start:s,end:e,text:t,fontFamily:'Inter',fontSize:42,color:'#f5f5f5',background:'rgba(0,0,0,0.65)',x:0,y:300,scale:1,opacity:1,rotation:0,speed:1,volume:1},'V2')) }} onAuto={autoCaptionsFromVideo} />}
                {panel === 'stickers' && <StickersPanel onAdd={(label)=>addClip('V2', normalizeClip({id:uid('stk'),type:'sticker',track:'V2',name:label,start:playhead,end:playhead+3,text:label,fontSize:72,x:0,y:0,scale:1,opacity:1,rotation:0,speed:1,volume:1,color:'#f5f5f5'},'V2'))} onUploadSticker={(f: File)=>handleUpload(f,'image','V2',true)} />}
                {panel === 'transitions' && <TransitionsPanel selected={selectedClip} onChange={updateClip} />}
                {panel === 'filters' && <FiltersPanel selected={selectedClip} onChange={updateClip} />}
                {panel === 'vfx' && <VfxPanel onAdd={(effectName: string)=>{ const end = Math.max(playhead + 3, edl.duration_seconds || playhead + 5); addClip('V2', normalizeClip({ id: uid('vfx'), type: 'effect', effectName, track: 'V2', name: effectName, start: playhead, end, x: 0, y: 0, scale: 1, opacity: 1, rotation: 0, speed: 1, volume: 1 }, 'V2')) }} />}
                {panel === 'effects' && <EffectsPanel selected={selectedClip} onChange={updateClip} onAddKeyframe={addKeyframe} onClearKeyframes={clearKeyframes} onArmTrack={armTracking} trackingActive={!!tracking} trackMsg={trackMsg} onRemoveBgLocal={removeBgOnDevice} bgBusy={bgBusy} bgMsg={bgMsg} />}
                {panel === 'audio' && <AudioPanel onUpload={(f: File)=>handleUpload(f,'audio')} assets={edl.assets.filter(a=>a.type==='audio')} onAdd={addAssetToTimeline} onSfx={generateSfx} />}
                {panel === 'templates' && <TemplatesPanelInline onApply={(tpl)=>{ useEditorStore.getState().applyTemplate(tpl) }} />}
                {panel === 'aiTools' && (
                  <AIToolsPanel
                    projectId={projectId!}
                    onAddAudioAsset={(asset: any) => {
                      addAsset({ id: asset.id, type: asset.type, name: asset.name, url: asset.url, storage_key: asset.storage_key, duration_seconds: asset.duration_seconds, width: asset.width, height: asset.height })
                      const dur = Math.max(1, asset.duration_seconds || 5)
                      addClip('A1', normalizeClip({ id: uid('clip'), type: 'audio', track: 'A1', name: asset.name, start: playhead, end: playhead + dur, sourceStart: 0, sourceEnd: dur, assetId: asset.id, storageKey: asset.storage_key, src: asset.url, x: 0, y: 0, scale: 1, opacity: 1, rotation: 0, speed: 1, volume: 1 }, 'A1'))
                    }}
                  />
                )}
                {panel === 'settings' && <div className="stack"><div className="muted">Project settings</div><div className="field"><label>Aspect ratio</label><div className="muted">{edl.aspect_ratio}</div></div><div className="field"><label>Resolution</label><div className="muted">{edl.width}×{edl.height}</div></div><a className="btn btn-secondary" href="/settings">Open AI Keys & account settings</a></div>}
              </div>
            </div>
          )}

          <div className="center">
            <div className="preview-area">
              <div className="preview-wrap" onClick={handleTrackClick} style={tracking ? { cursor: 'crosshair' } : undefined}>
                <div style={{aspectRatio: edl.aspect_ratio === '9:16' ? '9/16' : edl.aspect_ratio === '1:1' ? '1/1' : '16/9', height: '100%', maxHeight:'100%', maxWidth:'100%', position:'relative', background:'#000'}}>
                  <canvas ref={canvasRef} style={{width:'100%',height:'100%',objectFit:'contain', background:'#000', display:'block'}} />
                </div>
                {showScopes && (
                  <canvas ref={scopeRef} width={192} height={120} style={{position:'absolute', right:10, bottom:10, width:192, height:120, borderRadius:8, border:'1px solid #2a2a2a', background:'rgba(12,12,12,0.9)', zIndex:6}} />
                )}
              </div>
              <div className="preview-controls">
                <button className="btn btn-ghost" onClick={()=>{ setShuttle(0); setPlaying(!playing) }}>{playing?'Pause':'Play'}</button>
                <input ref={seekRef} className="seek" type="range" min={0} max={Math.max(edl.duration_seconds, 1)} step={0.01} value={playhead} onChange={e=>setPlayhead(Number(e.target.value))} />
                <span ref={timecodeRef} className="timecode">{formatTimecode(playhead)} / {formatTimecode(edl.duration_seconds || 0)}</span>
                <button className={`btn btn-ghost${showScopes ? ' toggle-on' : ''}`} onClick={()=>setShowScopes(!showScopes)} title="Live RGB histogram scopes">Scopes</button>
                <select value={edl.aspect_ratio} onChange={e=>{
                  const r = e.target.value as any
                  const dims = r==='9:16'?{w:1080,h:1920}:r==='1:1'?{w:1080,h:1080}:{w:1920,h:1080}
                  applyEdl({...edl, aspect_ratio:r, width:dims.w, height:dims.h})
                }} style={{width:90}}>
                  <option value="16:9">16:9</option>
                  <option value="9:16">9:16</option>
                  <option value="1:1">1:1</option>
                </select>
                <select value={edl.backgroundMode || 'black'} onChange={e=>applyEdl({...edl, backgroundMode: e.target.value})} style={{width:110}} title="Canvas background when media does not fill the frame">
                  <option value="black">BG: Black</option>
                  <option value="blur">BG: Blur fill</option>
                </select>
              </div>
            </div>
            <div className="properties-bar">
              <span style={{color:'#a3a3a3'}}>Clip properties</span>
              {selectedClip ? (<>
                <div className="prop"><label>X</label><input type="number" value={Math.round(selectedClip.x)} onChange={e=>updateClip(selectedClip.id,{x:Number(e.target.value)})} /></div>
                <div className="prop"><label>Y</label><input type="number" value={Math.round(selectedClip.y)} onChange={e=>updateClip(selectedClip.id,{y:Number(e.target.value)})} /></div>
                <div className="prop"><label>Scale</label><input type="number" step="0.1" value={selectedClip.scale} onChange={e=>updateClip(selectedClip.id,{scale:Number(e.target.value)})} /></div>
                <div className="prop"><label>Opacity</label><input type="number" step="0.1" min="0" max="1" value={selectedClip.opacity} onChange={e=>updateClip(selectedClip.id,{opacity:Number(e.target.value)})} /></div>
                <div className="prop"><label>Speed</label><input type="number" step="0.1" min="0.1" max="4" value={selectedClip.speed} onChange={e=>updateClip(selectedClip.id,{speed:Number(e.target.value)})} /></div>
                <div className="prop"><label>Vol</label><input type="number" step="0.1" min="0" max="2" value={selectedClip.volume} onChange={e=>updateClip(selectedClip.id,{volume:Number(e.target.value)})} /></div>
                <div className="prop"><label>Fade in</label><input type="number" step="0.1" min="0" max="10" value={selectedClip.fadeIn ?? 0} onChange={e=>updateClip(selectedClip.id,{fadeIn:Number(e.target.value)})} /></div>
                <div className="prop"><label>Fade out</label><input type="number" step="0.1" min="0" max="10" value={selectedClip.fadeOut ?? 0} onChange={e=>updateClip(selectedClip.id,{fadeOut:Number(e.target.value)})} /></div>
                <button className="btn btn-ghost" onClick={splitAtPlayhead}>Split (S)</button>
                <button className="btn btn-ghost" onClick={deleteSelected}>Delete</button>
              </>) : <span className="muted">Select a clip on the timeline</span>}
            </div>
          </div>
        </div>

        <div className="timeline">
          <div className="timeline-toolbar">
            <span className="muted">Timeline</span>
            <div style={{flex:1}} />
            <button className="btn btn-ghost" onClick={()=>setZoom(zoom-10)}>-</button>
            <span className="muted" style={{fontSize:12}}>{zoom}px/s</span>
            <button className="btn btn-ghost" onClick={()=>setZoom(zoom+10)}>+</button>
            <button className="btn btn-ghost" onClick={splitAtPlayhead} title="Split selected clip at playhead (S)">Split</button>
            <button className="btn btn-ghost" onClick={duplicateSelected} title="Duplicate selected clip (Ctrl+D)">Duplicate</button>
            <button className="btn btn-ghost" onClick={deleteSelected} title="Delete selected clip">Delete</button>
            <button className="btn btn-ghost" onClick={rippleDeleteSelected} title="Delete selected clip and close the gap on its track">Ripple del</button>
            <button className="btn btn-ghost" onClick={addMarkerAtPlayhead} title="Add marker at playhead (M)">◆ Marker</button>
            <button className={`btn btn-ghost${snapOn ? ' toggle-on' : ''}`} onClick={()=>setSnapOn(!snapOn)} title="Snap clip drags/trims to playhead and clip edges">Snap</button>
            <button className="btn btn-ghost" onClick={()=>addTrack('video')} title="Add a new video/overlay track on top">+ Video</button>
            <button className="btn btn-ghost" onClick={()=>addTrack('audio')} title="Add a new audio track">+ Audio</button>
            <button className="btn btn-ghost" onClick={()=>setShowShortcuts(true)} title="Keyboard shortcuts">?</button>
          </div>
          {(edl.markers || []).length > 0 && (
            <div className="markers-row">
              {(edl.markers || []).map(m => (
                <span key={m.id} className="marker-chip" onClick={()=>setPlayhead(m.t)} title={m.label}>
                  <span style={{color:m.color}}>◆</span> {formatTimecode(m.t)} {m.label}
                  <button className="marker-x" onClick={e=>{e.stopPropagation(); removeMarker(m.id)}} title="Remove marker">×</button>
                </span>
              ))}
            </div>
          )}
          <div className="timeline-body" onClick={onTimelineClick}>
            <div ref={pinRef} className="playhead-line" style={{left: 140 + playhead * zoom}} />
            <div className="ruler" style={{width: Math.max(800, (edl.duration_seconds+30)*zoom)}}>
              {Array.from({length: Math.ceil((edl.duration_seconds+30)/5)+1}, (_,i)=>i*5).map(sec => (
                <div key={sec} style={{position:'absolute',left:sec*zoom,top:0,bottom:0,borderLeft:'1px solid #2a2a2a',paddingLeft:4,fontSize:10,color:'#6b6b6b'}}>{sec}s</div>
              ))}
              {(edl.markers || []).map(m => (
                <button key={m.id} className="marker-pin" style={{left: m.t * zoom, color: m.color}} title={`${m.label} · ${formatTimecode(m.t)}`} onClick={e=>{e.stopPropagation(); setPlayhead(m.t)}}>◆</button>
              ))}
            </div>
            {edl.tracks.map(track => (
              <div key={track.id} className={`track-row ${track.kind==='audio'?'audio':''}`} data-track-id={track.id}>
                <div className="track-label">
                  <span>{track.label}</span>
                  <div className="track-tools">
                    {track.kind === 'audio' ? (<>
                      <button className={`track-tool${track.muted ? ' on' : ''}`} title="Mute track" onClick={e=>{e.stopPropagation(); toggleTrackFlag(track.id,'muted')}}>M</button>
                      <button className={`track-tool${track.solo ? ' on' : ''}`} title="Solo track" onClick={e=>{e.stopPropagation(); toggleTrackFlag(track.id,'solo')}}>S</button>
                    </>) : (
                      <button className={`track-tool${track.hidden ? ' on' : ''}`} title="Hide/show track" onClick={e=>{e.stopPropagation(); toggleTrackFlag(track.id,'hidden')}}>👁</button>
                    )}
                    {!['V2','V1','A1','A2'].includes(track.id) && track.clips.length === 0 && (
                      <button className="track-tool" title="Delete empty track" onClick={e=>{e.stopPropagation(); deleteTrack(track.id)}}>✕</button>
                    )}
                  </div>
                </div>
                <div className="track-lane" style={{width: Math.max(800, (edl.duration_seconds+30)*zoom)}}>
                  {track.clips.map(clip => {
                    const thumb = thumbCache.current.get(clip.assetId || clip.id)
                    const wave = waveformCache.current.get(clip.assetId || clip.id)
                    const w = Math.max(20, (clip.end-clip.start)*zoom)
                    return (
                      <div key={clip.id}
                        className={`clip ${track.kind} ${selectedClipId===clip.id?'selected':''} ${drag?.clipId===clip.id?'dragging':''}`}
                        style={{left: clip.start*zoom, width: w, backgroundImage: clip.type==='video' && thumb ? `linear-gradient(rgba(0,0,0,0.35),rgba(0,0,0,0.35)), url(${thumb})` : undefined, backgroundSize:'cover', backgroundPosition:'center'}}
                        onMouseDown={(e)=>startDragClip(e, clip, 'move')}
                        onClick={(e)=>{e.stopPropagation(); selectClip(clip.id)}}
                        title={clip.name}
                      >
                        <div className="clip-handle left" onMouseDown={(e)=>startDragClip(e, clip, 'trimStart')} />
                        <div style={{position:'relative', zIndex:2, pointerEvents:'none', display:'flex', alignItems:'center', gap:6}}>
                          {clip.type==='audio' && wave && <WaveMini samples={wave} width={Math.max(20,w-16)} height={24} />}
                          <span style={{whiteSpace:'nowrap', overflow:'hidden', textOverflow:'ellipsis'}}>{clip.name}</span>
                        </div>
                        <div className="clip-handle right" onMouseDown={(e)=>startDragClip(e, clip, 'trimEnd')} />
                      </div>
                    )
                  })}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
      {showShortcuts && (
        <div className="modal-backdrop" onClick={()=>setShowShortcuts(false)}>
          <div className="modal" onClick={e=>e.stopPropagation()}>
            <div className="modal-header">Keyboard shortcuts</div>
            <div className="modal-body">
              <div className="stack" style={{gap:8, fontSize:13}}>
                {[['Space','Play / pause'],['J / K / L','Shuttle reverse / stop / forward'],['← / →','Step one frame'],['S','Split at playhead'],['Ctrl+D','Duplicate selected'],['Delete','Delete selected clip'],['Ctrl+Z / Ctrl+Shift+Z','Undo / redo'],['M','Add marker at playhead'],['I / O','Trim selected clip in/out at playhead']].map(([k,v])=>(
                  <div key={k} className="row" style={{justifyContent:'space-between'}}><span className="mono">{k}</span><span className="muted">{v}</span></div>
                ))}
              </div>
            </div>
            <div className="modal-footer"><button className="btn btn-primary" onClick={()=>setShowShortcuts(false)}>Close</button></div>
          </div>
        </div>
      )}
    </div>
  )
}

function WaveMini({samples, width, height}:{samples:number[]; width:number; height:number}) {
  const bars = Math.max(10, Math.floor(width/3))
  const step = samples.length / bars
  return <svg width={width} height={height} style={{position:'absolute',left:8,right:8,top:'50%',transform:'translateY(-50%)',opacity:0.7}}>
    {Array.from({length:bars},(_,i)=>{
      const idx = Math.floor(i*step)
      const v = Math.max(0.05, samples[idx] || 0.05)
      const h2 = v*height
      return <rect key={i} x={i*3} y={(height-h2)/2} width={2} height={h2} fill="#a3a3a3" />
    })}
  </svg>
}

function MediaPanel({ onUpload, assets, onAdd, onOverlay, onRemoveBg }: { onUpload: (f:File, kind:'video'|'image'|'audio')=>void; assets:any[]; onAdd:(a:any)=>void; onOverlay:(a:any)=>void; onRemoveBg:(a:any)=>Promise<void> }) {
  const [busyBgId, setBusyBgId] = useState('')
  const [bgErr, setBgErr] = useState('')
  async function runRemoveBg(a: any) {
    setBusyBgId(a.id); setBgErr('')
    try { await onRemoveBg(a) } catch (e: any) { setBgErr(e.data?.error || e.message || 'Background removal failed.') } finally { setBusyBgId('') }
  }
  return (
    <div className="stack">
      <label className="btn btn-secondary" style={{cursor:'pointer'}}>Upload video<input type="file" accept="video/mp4,video/webm,video/quicktime" style={{display:'none'}} onChange={e=>{const f=e.target.files?.[0]; if(f) onUpload(f,'video'); e.currentTarget.value=''}} /></label>
      <label className="btn btn-secondary" style={{cursor:'pointer'}}>Upload image (JPG/PNG/WebP)<input type="file" accept="image/jpeg,image/png,image/webp" style={{display:'none'}} onChange={e=>{const f=e.target.files?.[0]; if(f) onUpload(f,'image'); e.currentTarget.value=''}} /></label>
      <label className="btn btn-secondary" style={{cursor:'pointer'}}>Upload audio<input type="file" accept="audio/*" style={{display:'none'}} onChange={e=>{const f=e.target.files?.[0]; if(f) onUpload(f,'audio'); e.currentTarget.value=''}} /></label>
      <div className="divider" />
      <div className="muted" style={{fontSize:12}}>Media</div>
      {assets.map(a => (
        <div key={a.id} className="list-row" style={{padding:10}}>
          <div style={{minWidth:0}}>
            <div style={{fontSize:12, fontWeight:500, overflow:'hidden', textOverflow:'ellipsis', whiteSpace:'nowrap'}}>{a.name}</div>
            <div className="muted" style={{fontSize:11}}>{a.type} {a.duration_seconds?` ${Math.round(a.duration_seconds)}s`:''}</div>
          </div>
          <div className="row" style={{gap:4}}>
            <button className="btn btn-ghost" onClick={()=>onAdd(a)} title="Append to the timeline end">Add</button>
            <button className="btn btn-ghost" onClick={()=>onOverlay(a)} title={a.type === 'audio' ? 'Place at the playhead on A1' : 'Overlay at the playhead on the top video track'}>{a.type === 'audio' ? 'At ⏵' : 'Overlay'}</button>
            {a.type === 'image' && <button className="btn btn-ghost" onClick={()=>runRemoveBg(a)} disabled={busyBgId===a.id} title="Remove background (remove.bg key from Settings)">{busyBgId===a.id ? '…' : 'BG ✂'}</button>}
          </div>
        </div>
      ))}
      {assets.length===0 && <div className="muted" style={{fontSize:12}}>No media yet.</div>}
      {bgErr && <div className="notice error" style={{fontSize:12}}>{bgErr}</div>}
      <div className="muted" style={{fontSize:12}}>Tip: drag any clip up/down between tracks to stack it as an overlay, or use + Video to add a new overlay track. BG ✂ removes an image background (needs your remove.bg key in Settings).</div>
    </div>
  )
}

function TextPanel({ onAdd, selected, onChange }: any) {
  return (
    <div className="stack">
      <button className="btn btn-primary" onClick={onAdd}>Add text</button>
      {selected && (selected.type==='text' || selected.type==='caption') && (
        <>
          <div className="field"><label>Text</label><textarea value={selected.text||''} onChange={e=>onChange(selected.id,{text:e.target.value})} /></div>
          <div className="field"><label>Font size</label><input type="number" value={selected.fontSize||48} onChange={e=>onChange(selected.id,{fontSize:Number(e.target.value)})} /></div>
          <div className="field"><label>Color</label><input value={selected.color||'#f5f5f5'} onChange={e=>onChange(selected.id,{color:e.target.value})} /></div>
          <div className="field"><label>Font family</label><select value={selected.fontFamily||'Inter'} onChange={e=>onChange(selected.id,{fontFamily:e.target.value})}>{['Inter','Roboto','Poppins','Montserrat','Oswald','Playfair Display','Source Sans 3','Bebas Neue','Lora','JetBrains Mono','Caveat','DM Serif Display'].map(f=><option key={f} value={f}>{f}</option>)}</select></div>
          <div className="field"><label>Entrance animation</label><select value={selected.textAnimation||'none'} onChange={e=>onChange(selected.id,{textAnimation:e.target.value})}>{['none','fade','pop','slide-up','bounce','typewriter'].map(a=><option key={a} value={a}>{a}</option>)}</select></div>
          <div className="field"><label>Animation duration (s)</label><input type="number" step="0.1" min="0.1" max="3" value={selected.textAnimationDuration ?? 0.6} onChange={e=>onChange(selected.id,{textAnimationDuration:Number(e.target.value)})} /></div>
          <div className="field"><label>Stroke width</label><input type="number" step="1" min="0" max="24" value={selected.strokeWidth ?? 0} onChange={e=>onChange(selected.id,{strokeWidth:Number(e.target.value)})} /></div>
          <div className="field"><label>Stroke color</label><input value={selected.strokeColor || '#000000'} onChange={e=>onChange(selected.id,{strokeColor:e.target.value})} /></div>
          <label className="row" style={{gap:8}}><input type="checkbox" checked={Boolean(selected.shadow)} onChange={e=>onChange(selected.id,{shadow:e.target.checked})} style={{height:16,width:16}} /><span style={{fontSize:12}}>Drop shadow</span></label>
        </>
      )}
      <div className="muted" style={{fontSize:12}}>Tip: add text, then select it on the timeline to edit.</div>
    </div>
  )
}

function CaptionsPanel({ edl, onAddCaption, onAuto }: any) {
  const [text, setText] = useState('Your caption here')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  async function runAuto() {
    setBusy(true); setErr(''); setMsg('')
    try {
      const n = await onAuto()
      setMsg(n ? `${n} caption clip(s) added from the transcript — select any caption on the timeline to edit its text and timing.` : 'No speech was detected in this video.')
    } catch (e: any) {
      setErr(e.data?.error || e.message || 'Auto captions failed.')
    } finally { setBusy(false) }
  }
  return (
    <div className="stack">
      <button className="btn btn-primary" onClick={runAuto} disabled={busy}>{busy ? 'Transcribing…' : 'Auto captions from video'}</button>
      <div className="muted" style={{fontSize:12}}>Uses your BYOK transcription key (Settings → AI Keys) on the selected/first video clip and adds editable caption clips. AutoCut candidates also include captions.</div>
      {err && <div className="notice error" style={{fontSize:12}}>{err}</div>}
      {msg && <div className="notice ok" style={{fontSize:12}}>{msg}</div>}
      <div className="divider" />
      <div className="field"><label>Caption text</label><textarea value={text} onChange={e=>setText(e.target.value)} /></div>
      <button className="btn btn-secondary" onClick={()=>onAddCaption(text, 0, Math.min(4, edl.duration_seconds||4))}>Add caption at start</button>
    </div>
  )
}

function StickersPanel({ onAdd, onUploadSticker }: { onAdd:(label:string)=>void; onUploadSticker:(f:File)=>void }) {
  const stickers = ['★','🔥','✅','❤️','😂','→','NEW','SALE','HOT','TIP','100%','💡','!','?','🎯','⚡','♥','●','■','▲','👍','👏','🎉','💯','⭐','❗','✔','✚','➤','♡']
  return (
    <div className="stack">
      <div style={{display:'grid', gridTemplateColumns:'repeat(4,1fr)', gap:8}}>
        {stickers.map(s => <button key={s} className="btn btn-secondary" onClick={()=>onAdd(s)} style={{height:48,fontSize:18}}>{s}</button>)}
      </div>
      <label className="btn btn-secondary" style={{cursor:'pointer'}}>Upload sticker image<input type="file" accept="image/png,image/webp,image/jpeg" style={{display:'none'}} onChange={e=>{const f=e.target.files?.[0]; if(f) onUploadSticker(f); e.currentTarget.value=''}} /></label>
      <div className="muted" style={{fontSize:12}}>Click a sticker to add it on V2 at the playhead, or upload your own PNG/WebP sticker (transparent images work best).</div>
    </div>
  )
}

function VfxPanel({ onAdd }: { onAdd:(effectName:string)=>void }) {
  const effects = [
    { id:'grain', name:'Film Grain', desc:'Animated analog noise texture over the whole frame.' },
    { id:'vignette', name:'Vignette', desc:'Darkened edges for a cinematic frame.' },
    { id:'spotlight', name:'Spotlight', desc:'Dark surround with a clear centre — focuses attention.' },
    { id:'light-leak', name:'Light Leak', desc:'Warm moving light bloom drifting across the frame.' },
    { id:'particles', name:'Particles', desc:'Floating dust/sparkle particles.' },
  ]
  return (
    <div className="stack">
      <div className="muted" style={{fontSize:12}}>VFX overlays are full-frame effects placed on V2 at the playhead. Select the effect clip on the timeline to change its opacity/position or trim its length.</div>
      {effects.map(e => (
        <div key={e.id} className="card" style={{padding:12}}>
          <div style={{fontWeight:600, fontSize:13}}>{e.name}</div>
          <div className="muted" style={{fontSize:12, margin:'4px 0 8px'}}>{e.desc}</div>
          <button className="btn btn-secondary" onClick={()=>onAdd(e.id)}>Add effect</button>
        </div>
      ))}
    </div>
  )
}

function TransitionsPanel({ selected, onChange }: any) {
  const opts = ['cut','fade','dissolve','wipe','slide','zoom']
  return (
    <div className="stack">
      <div className="muted" style={{fontSize:12}}>Select a clip and set its transition (fade applied at clip edges in export/preview).</div>
      <div className="field"><label>Transition</label><select value={selected?.transition || 'cut'} onChange={e=>selected && onChange(selected.id,{transition:e.target.value})} disabled={!selected}>{opts.map(o=><option key={o} value={o}>{o}</option>)}</select></div>
      <div className="field"><label>Duration (s)</label><input type="number" step="0.1" min="0" max="2" value={selected?.transitionDuration ?? 0.5} onChange={e=>selected && onChange(selected.id,{transitionDuration:Number(e.target.value)})} disabled={!selected} /></div>
    </div>
  )
}

function FiltersPanel({ selected, onChange }: any) {
  const filters = ['none','cinematic','warm','cool','vintage','black & white','vivid','contrast','golden','noir','pastel','cyberpunk','dreamy','retro','mono','sharpen']
  const adj = (key: string, label: string) => (
    <div className="field">
      <label>{label} ({selected?.[key] ?? 0})</label>
      <input type="range" min={-100} max={100} value={selected?.[key] ?? 0} onChange={e=>selected && onChange(selected.id,{[key]:Number(e.target.value)})} disabled={!selected} />
    </div>
  )
  return (
    <div className="stack">
      <div className="muted" style={{fontSize:12}}>Select a video/image clip on the timeline, then pick a filter look. Adjustments layer on top of any filter.</div>
      <div className="field"><label>Filter</label><select value={selected?.filter || 'none'} onChange={e=>selected && onChange(selected.id,{filter:e.target.value})} disabled={!selected}>{filters.map(f=><option key={f} value={f}>{f}</option>)}</select></div>
      <div className="field"><label>Intensity (0–100)</label><input type="range" min={0} max={100} value={selected?.filterIntensity ?? 100} onChange={e=>selected && onChange(selected.id,{filterIntensity:Number(e.target.value)})} disabled={!selected} /></div>
      <div className="divider" />
      <div className="section-title" style={{fontSize:13}}>Adjust</div>
      {adj('brightness','Brightness')}
      {adj('contrast','Contrast')}
      {adj('saturation','Saturation')}
      <div className="divider" />
      <div className="section-title" style={{fontSize:13}}>Color wheels</div>
      <div className="muted" style={{fontSize:12}}>Lift shadows · Gamma midtones · Gain highlights (DaVinci-style primaries)</div>
      {adj('lift','Lift')}
      {adj('gamma','Gamma')}
      {adj('gain','Gain')}
      {adj('temperature','Temperature')}
      <button className="btn btn-ghost" onClick={()=>selected && onChange(selected.id,{brightness:0,contrast:0,saturation:0,lift:0,gamma:0,gain:0,temperature:0})} disabled={!selected}>Reset adjustments</button>
    </div>
  )
}

function t_kf(k: any): string {
  const parts: string[] = []
  if (k.x != null) parts.push(`x${Math.round(k.x)}`)
  if (k.y != null) parts.push(`y${Math.round(k.y)}`)
  if (k.scale != null) parts.push(`s${Number(k.scale).toFixed(2)}`)
  if (k.opacity != null) parts.push(`o${Number(k.opacity).toFixed(2)}`)
  if (k.rotation != null) parts.push(`r${Math.round(k.rotation)}°`)
  return parts.length ? ` · ${parts.join(' ')}` : ''
}

const KF_FIELDS = [
  { id: 'scale', label: 'Scale', min: 0, max: 2, def: 1 },
  { id: 'opacity', label: 'Opacity', min: 0, max: 1, def: 1 },
  { id: 'x', label: 'X', min: -400, max: 400, def: 0 },
  { id: 'y', label: 'Y', min: -400, max: 400, def: 0 },
  { id: 'rotation', label: 'Rotation', min: -180, max: 180, def: 0 },
]

function KeyframeGraph({ selected, onChange }: any) {
  const [field, setField] = useState('scale')
  const [dragIdx, setDragIdx] = useState<number | null>(null)
  if (!selected) return null
  const dur = Math.max(0.1, (selected.end - selected.start) || 0.1)
  const def = KF_FIELDS.find(f => f.id === field) || KF_FIELDS[0]
  const W = 280, H = 110, pad = 8
  const pts = (selected.keyframes || [])
    .map((k: any, i: number) => ({ k, i }))
    .filter((p: any) => p.k[field] != null)
    .sort((a: any, b: any) => a.k.t - b.k.t)
  const xOf = (t: number) => pad + (t / dur) * (W - pad * 2)
  const yOf = (v: number) => { const p = Math.max(0, Math.min(1, (v - def.min) / (def.max - def.min))); return H - pad - p * (H - pad * 2) }
  const toGraph = (e: React.PointerEvent | React.MouseEvent) => {
    const svg = (e.currentTarget as Element).closest('svg') as unknown as SVGSVGElement | null
    const host = svg || (e.currentTarget as Element)
    const r = host.getBoundingClientRect()
    if (!r.width) return null
    const vx = ((e as any).clientX - r.left) / r.width * W
    const vy = ((e as any).clientY - r.top) / r.height * H
    const t = Math.max(0, Math.min(dur, (vx - pad) / (W - pad * 2) * dur))
    const p = Math.max(0, Math.min(1, (H - pad - vy) / (H - pad * 2)))
    return { t: Math.round(t * 100) / 100, v: Math.round((def.min + p * (def.max - def.min)) * 100) / 100 }
  }
  const movePoint = (origIdx: number, t: number, v: number) => {
    const kfs = (selected.keyframes || []).map((k: any, j: number) => (j === origIdx ? { ...k, t, [field]: v } : k)).sort((a: any, b: any) => a.t - b.t)
    onChange(selected.id, { keyframes: kfs })
  }
  return (
    <div className="stack">
      <div className="field"><label>Keyframe graph</label>
        <select value={field} onChange={e=>setField(e.target.value)}>{KF_FIELDS.map(f=><option key={f.id} value={f.id}>{f.label}</option>)}</select>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', background: '#111', border: '1px solid #2a2a2a', borderRadius: 8, touchAction: 'none' }}
        onPointerMove={e=>{ if (dragIdx == null) return; const g = toGraph(e); if (g) movePoint(dragIdx, g.t, g.v) }}
        onPointerUp={()=>setDragIdx(null)}
        onPointerLeave={()=>setDragIdx(null)}
        onClick={e=>{ if (dragIdx != null) return; const g = toGraph(e); if (!g) return; const kfs = [...(selected.keyframes || []), { t: g.t, [field]: g.v }].sort((a: any, b: any) => a.t - b.t); onChange(selected.id, { keyframes: kfs }) }}
      >
        {[0, 0.5, 1].map(p => <line key={p} x1={pad} x2={W-pad} y1={yOf(def.min + p*(def.max-def.min))} y2={yOf(def.min + p*(def.max-def.min))} stroke="#2a2a2a" strokeWidth="1" />)}
        {pts.length > 1 && <polyline points={pts.map((p:any) => `${xOf(p.k.t)},${yOf(p.k[field])}`).join(' ')} fill="none" stroke="#22c55e" strokeWidth="2" />}
        {pts.map((p: any) => (
          <circle key={p.i} cx={xOf(p.k.t)} cy={yOf(p.k[field])} r={6} fill="#22c55e" stroke="#000" strokeWidth="1.5" style={{cursor:'grab'}}
            onPointerDown={e=>{ e.stopPropagation(); setDragIdx(p.i); (e.target as Element).setPointerCapture?.(e.pointerId) }}
            onClick={e=>e.stopPropagation()}
          />
        ))}
      </svg>
      <div className="muted" style={{fontSize:11}}>Drag points to reshape the curve · click empty area to add a point · × in the list deletes a keyframe.</div>
    </div>
  )
}

function EffectsPanel({ selected, onChange, onAddKeyframe, onClearKeyframes, onArmTrack, trackingActive, trackMsg, onRemoveBgLocal, bgBusy, bgMsg }: any) {
  return (
    <div className="stack">
      <div className="muted" style={{fontSize:12}}>Opacity, scale, rotation and speed are also available in Clip properties. Keyframes support position, scale, opacity and rotation.</div>
      <div className="field"><label>Opacity</label><input type="range" min={0} max={1} step={0.05} value={selected?.opacity ?? 1} onChange={e=>selected && onChange(selected.id,{opacity:Number(e.target.value)})} disabled={!selected} /></div>
      <div className="field"><label>Scale</label><input type="number" step={0.1} value={selected?.scale ?? 1} onChange={e=>selected && onChange(selected.id,{scale:Number(e.target.value)})} disabled={!selected} /></div>
      <div className="field"><label>Rotation (deg)</label><input type="number" step={1} value={selected?.rotation ?? 0} onChange={e=>selected && onChange(selected.id,{rotation:Number(e.target.value)})} disabled={!selected} /></div>
      <div className="field"><label>Blend mode</label><select value={selected?.blendMode || 'source-over'} onChange={e=>selected && onChange(selected.id,{blendMode:e.target.value})} disabled={!selected}>{[['source-over','Normal'],['multiply','Multiply'],['screen','Screen'],['overlay','Overlay'],['soft-light','Soft light'],['hard-light','Hard light'],['difference','Difference']].map(([v,l])=><option key={v} value={v}>{l}</option>)}</select></div>
      <div className="divider" />
      <div className="section-title" style={{fontSize:13}}>Speed ramp</div>
      <div className="field"><label>Mode</label><select value={selected?.speedMode || 'constant'} onChange={e=>selected && onChange(selected.id,{speedMode:e.target.value})} disabled={!selected}>{[['constant','Constant'],['ramp-in','Ramp up'],['ramp-out','Ramp down'],['slow-fast','Slow → Fast']].map(([v,l])=><option key={v} value={v}>{l}</option>)}</select></div>
      <div className="divider" />
      <div className="section-title" style={{fontSize:13}}>Chroma key (green screen)</div>
      <label className="row" style={{gap:8}}><input type="checkbox" checked={Boolean(selected?.chromaKey)} onChange={e=>selected && onChange(selected.id,{chromaKey:e.target.checked})} disabled={!selected} style={{height:16,width:16}} /><span style={{fontSize:12}}>Enable chroma key</span></label>
      <div className="field"><label>Key color</label><input value={selected?.chromaColor || '#00ff00'} onChange={e=>selected && onChange(selected.id,{chromaColor:e.target.value})} disabled={!selected} /></div>
      <div className="field"><label>Similarity ({selected?.chromaSimilarity ?? 0.35})</label><input type="range" min={0.05} max={1} step={0.05} value={selected?.chromaSimilarity ?? 0.35} onChange={e=>selected && onChange(selected.id,{chromaSimilarity:Number(e.target.value)})} disabled={!selected} /></div>
      <div className="divider" />
      <div className="section-title" style={{fontSize:13}}>Mask</div>
      <div className="field"><label>Shape</label><select value={selected?.maskType || 'none'} onChange={e=>selected && onChange(selected.id,{maskType:e.target.value})} disabled={!selected}>{[['none','None'],['rect','Rectangle'],['circle','Circle'],['linear','Linear wipe']].map(([v,l])=><option key={v} value={v}>{l}</option>)}</select></div>
      <div className="field"><label>Mask size ({selected?.maskSize ?? 80}%)</label><input type="range" min={10} max={100} value={selected?.maskSize ?? 80} onChange={e=>selected && onChange(selected.id,{maskSize:Number(e.target.value)})} disabled={!selected} /></div>
      <div className="divider" />
      <div className="muted" style={{fontSize:12}}>Keyframes: move playhead, set transform, then add keyframe.</div>
      <div className="row"><button className="btn btn-secondary" onClick={onAddKeyframe} disabled={!selected}>Add keyframe</button><button className="btn btn-ghost" onClick={onClearKeyframes} disabled={!selected}>Clear</button></div>
      {selected?.keyframes?.length ? (
        <div className="stack">
          <div className="muted" style={{fontSize:12}}>{selected.keyframes.length} keyframe(s)</div>
          {selected.keyframes.map((k: any, i: number) => (
            <div key={i} className="list-row" style={{padding:8}}>
              <span className="mono" style={{fontSize:12}}>@{Number(k.t).toFixed(2)}s{t_kf(k)}</span>
              <button className="btn btn-ghost" onClick={()=>onChange(selected.id,{keyframes:selected.keyframes.filter((_:any,j:number)=>j!==i)})}>✕</button>
            </div>
          ))}
        </div>
      ) : <div className="muted" style={{fontSize:12}}>No keyframes.</div>}
      {selected && <KeyframeGraph selected={selected} onChange={onChange} />}
      <div className="divider" />
      <div className="section-title" style={{fontSize:13}}>Motion tracking</div>
      <div className="muted" style={{fontSize:12}}>Select a text/sticker/image clip, arm tracking, then click the moving subject in the preview. The selected clip will follow it with generated position keyframes.</div>
      <button className="btn btn-secondary" onClick={onArmTrack} disabled={!selected || trackingActive}>{trackingActive ? 'Click the subject in the preview…' : 'Track subject to this clip'}</button>
      {trackMsg && <div className="notice" style={{fontSize:12}}>{trackMsg}</div>}
      <div className="divider" />
      <div className="section-title" style={{fontSize:13}}>Background remover (on-device)</div>
      <div className="muted" style={{fontSize:12}}>MediaPipe selfie segmentation runs locally in your browser (no API key). Works best on people/portraits — grabs the current frame of the selected image/video clip and adds it back as a transparent PNG overlay.</div>
      <button className="btn btn-secondary" onClick={onRemoveBgLocal} disabled={!selected || bgBusy || !['image','video'].includes(selected?.type || '')}>{bgBusy ? 'Removing BG…' : 'Remove BG from this clip'}</button>
      {bgMsg && <div className="notice" style={{fontSize:12}}>{bgMsg}</div>}
    </div>
  )
}

function AudioPanel({ onUpload, assets, onAdd, onSfx }: any) {
  const [busySfx, setBusySfx] = useState('')
  async function gen(name: SfxName) {
    setBusySfx(name)
    try { await onSfx(name) } finally { setBusySfx('') }
  }
  return (
    <div className="stack">
      <label className="btn btn-secondary" style={{cursor:'pointer'}}>Upload audio<input type="file" accept="audio/*" style={{display:'none'}} onChange={e=>{const f=e.target.files?.[0]; if(f) onUpload(f); e.currentTarget.value=''}} /></label>
      <div className="muted" style={{fontSize:12}}>Add background music or voiceover you own or are licensed to use. Uploaded audio appears here and can be placed on A1/A2.</div>
      <div className="divider" />
      <div className="section-title" style={{fontSize:13}}>Sound effects (generated)</div>
      <div className="muted" style={{fontSize:12}}>Synthesized locally — click to add to A2 at the playhead as a real audio asset you can trim/move.</div>
      <div style={{display:'grid', gridTemplateColumns:'repeat(3,1fr)', gap:8}}>
        {SFX_LIST.map(s => (
          <button key={s.id} className="btn btn-secondary" onClick={()=>gen(s.id)} disabled={busySfx===s.id} style={{height:44}}>{busySfx===s.id ? '…' : s.label}</button>
        ))}
      </div>
      <div className="divider" />
      {assets.map((a:any)=> (<div key={a.id} className="list-row" style={{padding:10}}><div style={{fontSize:12}}>{a.name}</div><div className="row" style={{gap:4}}><button className="btn btn-ghost" onClick={()=>onAdd(a,'A1')}>Add</button><button className="btn btn-ghost" onClick={()=>onAdd(a,'A1','overlay')} title="Place at the playhead">At ⏵</button></div></div>))}
    </div>
  )
}

function TemplatesPanelInline({ onApply }: { onApply:(t:any)=>void }) {
  return (
    <div className="stack">
      {TEMPLATES.slice(0,10).map(t => (
        <div key={t.id} className="card" style={{padding:12}}>
          <div style={{fontWeight:600, fontSize:13}}>{t.name}</div>
          <div className="muted" style={{fontSize:12, margin:'4px 0 8px'}}>{t.category} · {t.description}</div>
          <button className="btn btn-secondary" onClick={()=>onApply(t)}>Apply</button>
        </div>
      ))}
      <a className="btn btn-ghost" href="/templates">Open templates gallery</a>
    </div>
  )
}

function AIToolsPanel({ projectId, onAddAudioAsset }: { projectId: string; onAddAudioAsset: (asset: any) => void }) {
  const [text, setText] = useState('')
  const [provider, setProvider] = useState('openai')
  const [voice, setVoice] = useState('')
  const [model, setModel] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')

  async function generateVoiceover() {
    if (!text.trim()) return
    setBusy(true); setErr(''); setMsg('')
    try {
      const res = await api<{ asset: any }>('/api/ai/voiceover/', {
        method: 'POST',
        body: JSON.stringify({ project_id: projectId, text: text.trim(), provider, voice: voice.trim(), model: model.trim() }),
      })
      onAddAudioAsset(res.asset)
      setMsg(`Voiceover added to A1 at the playhead (${Math.round(res.asset.duration_seconds || 0)}s). Drag it on the timeline to reposition.`)
    } catch (e: any) {
      setErr(e.data?.error || e.message || 'Voiceover generation failed.')
    } finally {
      setBusy(false)
    }
  }

  const pipelineTools = [
    { name: 'Auto Captions', description: 'Generated with Auto Cut from word timestamps, then editable as caption clips.' },
    { name: 'Silence Removal', description: 'Long pauses are cut from Auto Cut candidates before captions are timed.' },
    { name: 'Auto Reframe 9:16', description: 'Auto Cut tracks the primary face where available and falls back to a blurred-pad reframe.' },
  ]

  return (
    <div className="stack">
      <div className="card" style={{padding:12}}>
        <div style={{fontWeight:600}}>AI Auto Cut (Shorts machine)</div>
        <div className="muted" style={{fontSize:12, margin:'6px 0 10px'}}>Import a long video, transcribe, score strongest moments, auto-cut, caption, reframe 9:16.</div>
        <a className="btn btn-primary" href={`/autocut?projectId=${projectId}`}>Open Auto Cut</a>
      </div>
      {pipelineTools.map(tool => (
        <div key={tool.name} className="list-row" style={{padding:12}}>
          <div>
            <div style={{fontSize:13, fontWeight:500}}>{tool.name}</div>
            <div className="muted" style={{fontSize:11}}>{tool.description}</div>
          </div>
          <a className="btn btn-ghost" href={`/autocut?projectId=${projectId}`}>Use</a>
        </div>
      ))}

      <div className="card" style={{padding:12}}>
        <div style={{fontWeight:600}}>Voiceover</div>
        <div className="muted" style={{fontSize:12, margin:'6px 0 10px'}}>Generate speech with your own ElevenLabs or OpenAI-compatible key. The result is added to A1 at the playhead.</div>
        <div className="field"><label>Text</label><textarea value={text} onChange={e => setText(e.target.value)} rows={4} placeholder="Type the voiceover script..." /></div>
        <div className="field">
          <label>Provider</label>
          <select value={provider} onChange={e => setProvider(e.target.value)}>
            <option value="openai">OpenAI speech</option>
            <option value="elevenlabs">ElevenLabs</option>
            <option value="custom">Custom OpenAI-compatible speech</option>
          </select>
        </div>
        <div className="field"><label>{provider === 'elevenlabs' ? 'Voice ID' : 'Voice'}</label><input value={voice} onChange={e => setVoice(e.target.value)} placeholder={provider === 'elevenlabs' ? 'ElevenLabs voice ID' : 'alloy'} /></div>
        <div className="field"><label>Model (optional)</label><input value={model} onChange={e => setModel(e.target.value)} placeholder={provider === 'elevenlabs' ? 'eleven_multilingual_v2' : 'gpt-4o-mini-tts'} /></div>
        {err && <div className="notice error" style={{fontSize:12}}>{err}</div>}
        {msg && <div className="notice ok" style={{fontSize:12}}>{msg}</div>}
        <button className="btn btn-primary" onClick={generateVoiceover} disabled={busy || !text.trim()}>{busy ? 'Generating...' : 'Generate voiceover'}</button>
        <div className="muted" style={{fontSize:11, marginTop:8}}>No key saved yet? <a href="/settings">Add one in Settings</a>. Manual editing works without any AI key.</div>
      </div>

      <div className="notice" style={{fontSize:12}}>AI results are a starting point — every cut/caption/effect remains editable on the timeline.</div>
    </div>
  )
}

async function probeMedia(file: File, kind: 'video'|'image'|'audio'): Promise<{duration:number;width:number;height:number}> {
  const url = URL.createObjectURL(file)
  try {
    if (kind === 'image') {
      const img = await loadImage(url)
      return { duration: 0, width: img.naturalWidth, height: img.naturalHeight }
    }
    const el = document.createElement(kind === 'audio' ? 'audio' : 'video')
    el.preload = 'metadata'
    el.src = url
    await new Promise<void>((resolve, reject) => { el.onloadedmetadata = () => resolve(); el.onerror = () => reject(new Error('Could not read media metadata')) })
    const duration = Number.isFinite(el.duration) ? el.duration : 0
    const width = (el as HTMLVideoElement).videoWidth || 0
    const height = (el as HTMLVideoElement).videoHeight || 0
    return { duration, width, height }
  } finally { URL.revokeObjectURL(url) }
}

function loadImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => { const img = new Image(); img.onload = () => resolve(img); img.onerror = reject; img.src = src })
}

async function captureThumb(src: string): Promise<string | null> {
  try {
    const v = document.createElement('video')
    v.src = src; v.crossOrigin='anonymous'; v.preload='auto'; v.muted=true
    await new Promise<void>((res) => { v.onloadeddata = () => res(); v.onerror = () => res() })
    try { v.currentTime = Math.min(0.1, (v.duration||1)/3) } catch {}
    await new Promise(r=>setTimeout(r, 250))
    const c = document.createElement('canvas'); c.width = 160; c.height = 90
    const ctx = c.getContext('2d')!
    ctx.drawImage(v, 0, 0, 160, 90)
    return c.toDataURL('image/jpeg', 0.6)
  } catch { return null }
}

async function buildWaveform(src: string): Promise<number[]> {
  const AC: any = (window as any).AudioContext || (window as any).webkitAudioContext
  if (!AC) return []
  const ctx = new AC()
  try {
    const resp = await fetch(src)
    const arr = await resp.arrayBuffer()
    const buf = await ctx.decodeAudioData(arr.slice(0))
    const data = buf.getChannelData(0)
    const buckets = 120
    const block = Math.floor(data.length / buckets) || 1
    const out: number[] = []
    for (let i=0;i<buckets;i++) {
      let sum = 0
      for (let j=0;j<block;j++) { const v = data[i*block+j] || 0; sum += Math.abs(v) }
      out.push(Math.min(1, (sum/block)*4))
    }
    return out
  } finally { try { ctx.close() } catch {} }
}
