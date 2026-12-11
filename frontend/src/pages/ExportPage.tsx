import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api, apiUrl } from '../api/client'
import { useEditorStore } from '../editor/store'
import { drawClipToCanvas } from '../editor/render'
import { sourceTimeAt, speedCurveAt } from '../editor/renderUtils'

type Job = { id:string; state:string; progress_pct:number; eta_seconds:number|null; error:string; download_url:string }

export default function ExportPage() {
  const { projectId } = useParams()
  const nav = useNavigate()
  const { edl, loadProject } = useEditorStore()
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  const [progress, setProgress] = useState(0)
  const [running, setRunning] = useState(false)
  const [downloadUrl, setDownloadUrl] = useState('')
  const [lastBlob, setLastBlob] = useState<Blob | null>(null)
  const [lastExt, setLastExt] = useState('mp4')
  const [savingAsset, setSavingAsset] = useState(false)
  const [savedAssetId, setSavedAssetId] = useState('')
  const [resolution, setResolution] = useState<'1080p'|'720p'|'4k'>('1080p')
  const [quality, setQuality] = useState<'high'|'medium'>('high')
  const [aspect, setAspect] = useState<'16:9'|'9:16'|'1:1'>('16:9')
  const cancelRef = useRef(false)

  useEffect(() => { if(projectId) loadProject(projectId).then(()=>{ setAspect(useEditorStore.getState().edl.aspect_ratio as any) }).catch(e=>setErr(e.message)).finally(()=>setLoading(false)) }, [projectId, loadProject])

  const duration = edl.duration_seconds || 0
  const isShort = duration <= 120.5
  const dims = useMemo(() => {
    const h = resolution === '4k' ? 2160 : resolution === '1080p' ? 1080 : 720
    if (aspect === '9:16') return { w: Math.round(h*9/16), h }
    if (aspect === '1:1') return { w: h, h }
    return { w: Math.round(h*16/9), h }
  }, [resolution, aspect])

  async function exportBrowser() {
    setErr(''); setMsg(''); setDownloadUrl(''); setLastBlob(null); setSavedAssetId(''); setProgress(0)
    if (duration <= 0) { setErr('Nothing to export. Add clips to the timeline first.'); return }
    if (duration > 120.5) { setErr('Browser export is for shorts up to 2 minutes. Use server render for longer videos (paid feature).'); return }
    cancelRef.current = false
    setRunning(true)
    try {
      const blob = await renderInBrowser(edl, dims.w, dims.h, (p) => setProgress(p), () => cancelRef.current, quality)
      const url = URL.createObjectURL(blob)
      setDownloadUrl(url)
      const a = document.createElement('a')
      a.href = url
      const ext = blob.type.includes('mp4') ? 'mp4' : (blob.type.includes('webm') ? 'webm' : 'mp4')
      a.download = `${(edl.name||'export').replace(/[^a-z0-9-_ ]/gi,'_')}.${ext}`
      document.body.appendChild(a); a.click(); a.remove()
      setLastBlob(blob)
      setLastExt(ext)
      setMsg(`Export complete. ${ext.toUpperCase()} downloaded (no watermark). Save it as a project asset to publish it later.`)
    } catch(e:any) {
      if (e?.message === 'canceled') setErr('Export canceled.')
      else setErr(e.message || 'Export failed')
    } finally { setRunning(false) }
  }

  async function saveExportAsAsset() {
    if (!lastBlob || !projectId) return
    setSavingAsset(true); setErr(''); setMsg('')
    try {
      const filename = `${(edl.name || 'export').replace(/[^a-z0-9-_ ]/gi, '_')}.${lastExt}`
      const contentType = lastBlob.type || (lastExt === 'webm' ? 'video/webm' : 'video/mp4')
      const up = await api<any>('/api/projects/upload-url/', {
        method: 'POST',
        body: JSON.stringify({ filename, content_type: contentType, size_bytes: lastBlob.size, kind: 'video' }),
      })
      let res: Response
      if (String(up.upload_url).startsWith('/api/projects/local-upload/')) {
        const csrf = await (await fetch(apiUrl('/api/accounts/csrf/'), { credentials: 'include' })).json()
        res = await fetch(apiUrl(up.upload_url), {
          method: 'PUT',
          headers: { 'Content-Type': contentType, 'X-CSRFToken': csrf.csrfToken },
          credentials: 'include',
          body: lastBlob,
        })
      } else {
        res = await fetch(up.upload_url, {
          method: 'PUT',
          headers: { 'Content-Type': contentType },
          body: lastBlob,
        })
      }
      if (!res.ok) throw new Error('Uploading the export as a project asset failed.')
      const assetRes = await api<{ asset: any }>('/api/projects/assets/', {
        method: 'POST',
        body: JSON.stringify({
          project_id: projectId,
          type: 'video',
          name: filename,
          storage_key: up.storage_key,
          content_type: contentType,
          size_bytes: lastBlob.size,
          duration_seconds: duration,
          width: dims.w,
          height: dims.h,
          source: 'generated',
          metadata: { kind: 'browser_export', resolution, aspect_ratio: aspect, quality },
        }),
      })
      setSavedAssetId(assetRes.asset.id)
      setMsg('Export saved as a project asset. You can publish it from the Publish page.')
    } catch (e: any) {
      setErr(e.data?.error || e.message || 'Saving the export failed.')
    } finally {
      setSavingAsset(false)
    }
  }

  async function requestServerRender() {
    setErr(''); setMsg('')
    try {
      await api<{job: Job}>('/api/renders/', { method:'POST', body: JSON.stringify({ project_id: projectId, edl, duration_seconds: duration, resolution, aspect_ratio: aspect }) })
      setMsg('Render job created. See Render Jobs for progress.')
      nav('/renders')
    } catch(e:any) {
      setErr(e.data?.error || e.message)
    }
  }

  if (loading) return <div className="auth-page"><div className="muted">Loading...</div></div>

  return (
    <div className="app">
      <div className="topbar">
        <div className="topbar-left"><button className="btn btn-ghost" onClick={()=>nav(`/editor/${projectId}`)}>← Editor</button><div style={{fontWeight:600}}>Export</div></div>
        <div className="topbar-right"></div>
      </div>
      <div className="page" style={{overflow:'auto', maxWidth:860}}>
        <h1 className="page-title" style={{marginBottom:20}}>Export</h1>
        {err && <div className="notice error" style={{marginBottom:16}}>{err}</div>}
        {msg && <div className="notice ok" style={{marginBottom:16}}>{msg}</div>}

        <div className="card" style={{padding:20, marginBottom:20}}>
          <div className="stack">
            <div className="field"><label>Deliver preset</label>
              <div className="row" style={{flexWrap:'wrap'}}>
                <button className="btn btn-secondary" onClick={()=>{setAspect('16:9'); setResolution('1080p'); setQuality('high')}}>YouTube 1080p</button>
                <button className="btn btn-secondary" onClick={()=>{setAspect('9:16'); setResolution('1080p'); setQuality('high')}}>Shorts / TikTok 9:16</button>
                <button className="btn btn-secondary" onClick={()=>{setAspect('1:1'); setResolution('1080p'); setQuality('high')}}>Instagram 1:1</button>
                <button className="btn btn-secondary" onClick={()=>{setAspect('16:9'); setResolution('4k'); setQuality('high')}}>YouTube 4K</button>
              </div>
            </div>
            <div className="field"><label>Format</label><select value="mp4" disabled><option value="mp4">MP4</option></select></div>
            <div className="field"><label>Resolution</label><select value={resolution} onChange={e=>setResolution(e.target.value as any)}><option value="1080p">1080p</option><option value="720p">720p</option><option value="4k">4K</option></select></div>
            <div className="field"><label>Aspect ratio</label><select value={aspect} onChange={e=>setAspect(e.target.value as any)}><option value="16:9">16:9</option><option value="9:16">9:16</option><option value="1:1">1:1</option></select></div>
            <div className="field"><label>Quality</label><select value={quality} onChange={e=>setQuality(e.target.value as any)}><option value="high">High</option><option value="medium">Medium</option></select></div>
            <div className="muted" style={{fontSize:12}}>Duration: {duration.toFixed(1)}s · Output: {dims.w}x{dims.h} · No watermark</div>
          </div>
        </div>

        <div className="card" style={{padding:20, marginBottom:20}}>
          <div className="section-title">Short export (browser, free)</div>
          <p className="muted" style={{fontSize:12, marginBottom:12}}>For videos up to 2 minutes. Uses WebCodecs + MP4 muxing when available; falls back to MediaRecorder if needed. Keep this tab open during export.</p>
          {!isShort && <div className="notice warn" style={{marginBottom:12}}>This project is longer than 2 minutes ({duration.toFixed(1)}s). Browser export is disabled for long videos. Use server render below (paid feature).</div>}
          <div className="row">
            <button className="btn btn-primary" onClick={exportBrowser} disabled={running || !isShort}> {running ? 'Exporting...' : 'Export in browser'}</button>
            {running && <button className="btn btn-secondary" onClick={()=>{cancelRef.current=true}}>Cancel</button>}
          </div>
          {(running || progress>0) && <div style={{marginTop:12}}><div className="progress"><div className="progress-fill" style={{width:`${progress}%`}} /></div><div className="muted" style={{fontSize:12, marginTop:6}}>{progress}%</div></div>}
          {downloadUrl && (
            <div className="row" style={{marginTop:12, gap:8}}>
              <a className="btn btn-secondary" href={downloadUrl} download={`${(edl.name||'export').replace(/[^a-z0-9-_ ]/gi,'_')}.${lastExt}`}>Download export</a>
              {savedAssetId ? (
                <button className="btn btn-primary" onClick={() => nav(`/publish/${projectId}`)}>Publish saved export</button>
              ) : (
                <button className="btn btn-primary" onClick={saveExportAsAsset} disabled={savingAsset || !lastBlob}>{savingAsset ? 'Saving...' : 'Save as project asset'}</button>
              )}
            </div>
          )}
        </div>

        <div className="card" style={{padding:20}}>
          <div className="section-title">Long render (server, paid feature)</div>
          <p className="muted" style={{fontSize:12, marginBottom:12}}>Long videos are rendered on the server (FFmpeg worker) and stored in R2. This is a paid feature (uses server compute). You need render credits/entitlement. No payment gateway in this build.</p>
          <button className="btn btn-secondary" onClick={requestServerRender}>Request server render</button>
        </div>
      </div>
    </div>
  )
}

type AnyClip = any

async function renderInBrowser(edl: any, width: number, height: number, onProgress:(p:number)=>void, isCanceled:()=>boolean, quality:'high'|'medium'): Promise<Blob> {
  const clips: AnyClip[] = (edl.tracks || []).flatMap((t:any) => (t.clips||[]).map((c:any)=>({ ...c, trackKind: t.kind, trackId: t.id })))
  const hiddenTracks = new Set((edl.tracks || []).filter((t:any) => t.hidden).map((t:any) => t.id))
  const trackRank: Record<string, number> = {}
  ;(edl.tracks || []).forEach((t:any, i:number) => { trackRank[t.id] = (edl.tracks.length - i) })
  const duration = Math.max(0.1, edl.duration_seconds || 0)
  const fps = 30
  const totalFrames = Math.max(1, Math.floor(duration * fps))

  const mediaMap = new Map<string, HTMLVideoElement | HTMLImageElement>()
  for (const c of clips) {
    if ((c.type === 'video' || c.type === 'audio') && c.src && !mediaMap.has(c.id)) {
      const v = document.createElement('video')
      v.src = c.src
      v.crossOrigin = 'anonymous'
      v.preload = 'auto'
      v.muted = false
      v.volume = typeof c.volume === 'number' ? c.volume : 1
      await new Promise<void>((resolve) => { v.onloadeddata = () => resolve(); v.onerror = () => resolve(); })
      mediaMap.set(c.id, v)
    } else if (c.type === 'image' && c.src && !mediaMap.has(c.id)) {
      const img = new Image(); img.crossOrigin = 'anonymous'; img.src = c.src
      await new Promise<void>((resolve)=>{ img.onload=()=>resolve(); img.onerror=()=>resolve() })
      mediaMap.set(c.id, img)
    }
  }

  const canvas = document.createElement('canvas')
  canvas.width = width; canvas.height = height
  const ctx = canvas.getContext('2d')!

  let mixedAudio: AudioBuffer | null = null
  try { mixedAudio = await renderMixedAudio(clips, mediaMap, duration, edl) } catch (e) { console.warn('Audio mix failed, exporting video-only', e) }

  const hasWebCodecs = typeof (window as any).VideoEncoder !== 'undefined'
  if (hasWebCodecs) {
    try {
      return await renderWithWebCodecs({ canvas, ctx, clips, mediaMap, duration, fps, totalFrames, width, height, onProgress, isCanceled, mixedAudio, quality, backgroundMode: edl.backgroundMode || 'black', hiddenTracks, trackRank })
    } catch (e) {
      console.warn('WebCodecs export failed, falling back to MediaRecorder', e)
    }
  }
  return await renderWithMediaRecorder({ canvas, ctx, clips, mediaMap, duration, fps, totalFrames, width, height, onProgress, isCanceled, mixedAudio, quality, backgroundMode: edl.backgroundMode || 'black', hiddenTracks, trackRank })
}

async function renderMixedAudio(clips: AnyClip[], mediaMap: Map<string, any>, duration: number, edl?: any): Promise<AudioBuffer | null> {
  const mutedIds = new Set((edl?.tracks || []).filter((t:any) => t.muted).map((t:any) => t.id))
  const soloAudioIds = new Set((edl?.tracks || []).filter((t:any) => t.kind === 'audio' && t.solo).map((t:any) => t.id))
  const audioClips = clips.filter(c => (c.type === 'audio' || c.type === 'video') && c.src && !mutedIds.has(c.trackId) && !(c.type === 'audio' && soloAudioIds.size > 0 && !soloAudioIds.has(c.trackId)))
  if (audioClips.length === 0) return null
  const sampleRate = 44100
  const length = Math.max(1, Math.ceil(duration * sampleRate))
  const off = new OfflineAudioContext(2, length, sampleRate)
  for (const c of audioClips) {
    try {
      const resp = await fetch(c.src)
      const arr = await resp.arrayBuffer()
      const buf = await off.decodeAudioData(arr.slice(0))
      const src = off.createBufferSource()
      src.buffer = buf
      const gain = off.createGain()
      const vol = typeof c.volume === 'number' ? c.volume : 1
      gain.gain.value = vol
      const speed = c.speed && c.speed > 0 ? c.speed : 1
      src.playbackRate.value = speed
      src.connect(gain).connect(off.destination)
      const start = Math.max(0, c.start)
      const offset = Math.max(0, c.sourceStart || 0)
      const clipDur = Math.max(0, (c.end - c.start))
      const fadeIn = Math.max(0, Math.min(clipDur, Number(c.fadeIn ?? 0) || 0))
      const fadeOut = Math.max(0, Math.min(clipDur, Number(c.fadeOut ?? 0) || 0))
      if (fadeIn > 0 || fadeOut > 0) {
        const endT = start + clipDur
        if (fadeIn > 0) {
          gain.gain.setValueAtTime(0.0001, start)
          gain.gain.exponentialRampToValueAtTime(Math.max(vol, 0.0002), start + fadeIn)
        }
        if (fadeOut > 0) {
          gain.gain.setValueAtTime(Math.max(vol, 0.0002), Math.max(start + fadeIn, endT - fadeOut))
          gain.gain.exponentialRampToValueAtTime(0.0001, endT)
        }
      }
      if (clipDur > 0 && (c.speedMode || 'constant') !== 'constant') {
        const pts = 24
        const curve = new Float32Array(pts)
        for (let i = 0; i < pts; i++) curve[i] = speed * speedCurveAt(c, i / (pts - 1))
        src.playbackRate.setValueCurveAtTime(curve, start, clipDur)
      }
      if (clipDur > 0) src.start(start, offset, Math.max(0.01, clipDur * speed))
    } catch (e) {
      console.warn('Audio clip decode failed', c.name, e)
    }
  }
  return await off.startRendering()
}

async function renderWithWebCodecs(opts: any): Promise<Blob> {
  const { canvas, ctx, clips, mediaMap, duration, fps, totalFrames, width, height, onProgress, isCanceled, mixedAudio, quality } = opts
  const muxerMod: any = await import('mp4-muxer')
  const target = new muxerMod.ArrayBufferTarget()
  const muxerOpts: any = { target, video: { codec: 'avc', width, height }, fastStart: 'in-memory' }

  const hasAudio = !!mixedAudio && mixedAudio.length > 0 && typeof (window as any).AudioEncoder !== 'undefined'
  if (hasAudio) {
    muxerOpts.audio = { codec: 'aac', numberOfChannels: mixedAudio.numberOfChannels, sampleRate: mixedAudio.sampleRate }
  }
  const muxer = new muxerMod.Muxer(muxerOpts)

  const videoBitrate = quality === 'high' ? 6_000_000 : 3_000_000
  const videoEncoder = new (window as any).VideoEncoder({
    output: (chunk: any, meta: any) => muxer.addVideoChunk(chunk, meta),
    error: (e: any) => { console.error('VideoEncoder error', e) },
  })
  // Use a broadly supported H.264 profile
  const codec = 'avc1.4d0028' // Main profile level 4.0 works well for 1080p
  videoEncoder.configure({ codec, width, height, bitrate: videoBitrate, framerate: fps })

  // Encode audio if present
  if (hasAudio) {
    const audioEncoder = new (window as any).AudioEncoder({
      output: (chunk: any, meta: any) => muxer.addAudioChunk(chunk, meta),
      error: (e: any) => { console.error('AudioEncoder error', e); throw e },
    })
    let audioConfigured = false
    try {
      const audioConfig = { codec: 'mp4a.40.2', numberOfChannels: mixedAudio.numberOfChannels, sampleRate: mixedAudio.sampleRate, bitrate: 128000 }
      const support = (window as any).AudioEncoder.isConfigSupported ? await (window as any).AudioEncoder.isConfigSupported(audioConfig) : { supported: true }
      if (support.supported) { audioEncoder.configure(audioConfig); audioConfigured = true }
    } catch {}
    if (audioConfigured) {
      const chunkFrames = 1024
      const total = mixedAudio.length
      const channels = mixedAudio.numberOfChannels
      const planar = new Float32Array(total * channels)
      for (let ch = 0; ch < channels; ch++) planar.set(mixedAudio.getChannelData(ch), ch * total)
      for (let offset = 0; offset < total; offset += chunkFrames) {
        if (isCanceled()) { try{audioEncoder.close()}catch{}; try{videoEncoder.close()}catch{}; throw new Error('canceled') }
        const size = Math.min(chunkFrames, total - offset)
        const chunk = new Float32Array(size * channels)
        for (let ch = 0; ch < channels; ch++) {
          chunk.set(planar.subarray(ch*total + offset, ch*total + offset + size), ch*size)
        }
        const audioData = new (window as any).AudioData({
          format: 'f32-planar',
          sampleRate: mixedAudio.sampleRate,
          numberOfFrames: size,
          numberOfChannels: channels,
          timestamp: Math.round((offset / mixedAudio.sampleRate) * 1_000_000),
          data: chunk,
        })
        audioEncoder.encode(audioData)
        audioData.close()
      }
      await audioEncoder.flush()
      audioEncoder.close()
    } else {
      try { audioEncoder.close() } catch {}
      // No AAC encoder support - fall back so audio is preserved via MediaRecorder
      try { videoEncoder.close() } catch {}
      throw new Error('AAC AudioEncoder not supported; falling back to MediaRecorder')
    }
  }

  const frameDurationUs = Math.round(1_000_000 / fps)
  for (let i = 0; i < totalFrames; i++) {
    if (isCanceled()) { try { videoEncoder.close() } catch {}; throw new Error('canceled') }
    const t = i / fps
    await drawFrame(ctx, clips, mediaMap, t, width, height, opts.backgroundMode || 'black', opts.hiddenTracks, opts.trackRank)
    const frame = new (window as any).VideoFrame(canvas, { timestamp: i * frameDurationUs, duration: frameDurationUs })
    videoEncoder.encode(frame, { keyFrame: i % (fps * 2) === 0 })
    frame.close()
    if (i % 5 === 0) onProgress(Math.round((i / totalFrames) * 100))
    await new Promise(r => setTimeout(r, 0))
  }
  await videoEncoder.flush()
  videoEncoder.close()
  muxer.finalize()
  onProgress(100)
  return new Blob([target.buffer], { type: 'video/mp4' })
}

async function renderWithMediaRecorder(opts: any): Promise<Blob> {
  const { canvas, ctx, clips, mediaMap, duration, fps, totalFrames, width, height, onProgress, isCanceled, mixedAudio, quality } = opts
  const videoStream = canvas.captureStream(fps)
  let audioStream: MediaStream | null = null
  let liveCtx: AudioContext | null = null
  if (mixedAudio) {
    try {
      const AC: any = (window as any).AudioContext || (window as any).webkitAudioContext
      liveCtx = new AC()
      const dest = liveCtx!.createMediaStreamDestination()
      const src = liveCtx!.createBufferSource()
      src.buffer = mixedAudio
      src.connect(dest)
      audioStream = dest.stream
      ;(audioStream as any).__start = () => { try { src.start() } catch {} }
    } catch (e) { console.warn('audio stream for recorder failed', e) }
  }
  const combined = new MediaStream([
    ...videoStream.getVideoTracks(),
    ...(audioStream ? audioStream.getAudioTracks() : []),
  ])
  const chunks: BlobPart[] = []
  const mime = MediaRecorder.isTypeSupported('video/webm;codecs=vp9,opus')
    ? 'video/webm;codecs=vp9,opus'
    : (MediaRecorder.isTypeSupported('video/webm;codecs=vp8,opus') ? 'video/webm;codecs=vp8,opus' : 'video/webm')
  const rec = new MediaRecorder(combined, { mimeType: mime, videoBitsPerSecond: quality==='high'?6_000_000:3_000_000 })
  rec.ondataavailable = (e) => { if (e.data.size > 0) chunks.push(e.data) }
  const done = new Promise<Blob>((resolve) => { rec.onstop = () => resolve(new Blob(chunks, { type: rec.mimeType })) })
  if (audioStream && (audioStream as any).__start) { try { (audioStream as any).__start() } catch {} }
  rec.start(250)
  for (let i = 0; i < totalFrames; i++) {
    if (isCanceled()) { try { rec.stop() } catch {}; if (liveCtx) try{liveCtx.close()}catch{}; throw new Error('canceled') }
    const t = i / fps
    await drawFrame(ctx, clips, mediaMap, t, width, height, opts.backgroundMode || 'black', opts.hiddenTracks, opts.trackRank)
    if (i % 5 === 0) onProgress(Math.round((i / totalFrames) * 100))
    await sleep(1000 / fps)
  }
  await sleep(300)
  rec.stop()
  if (liveCtx) { try { liveCtx.close() } catch {} }
  onProgress(100)
  return await done
}

async function drawFrame(ctx: CanvasRenderingContext2D, clips: any[], mediaMap: Map<string, any>, t: number, w: number, h: number, backgroundMode = 'black', hiddenTracks?: Set<string>, trackRank?: Record<string, number>) {
  ctx.save(); ctx.fillStyle = '#000'; ctx.fillRect(0,0,w,h); ctx.restore()
  const rankOf = (c:any) => trackRank?.[c.trackId || c.track] ?? (c.track === 'V2' ? 2 : 1)
  const ordered = clips.filter(c => t >= c.start && t < c.end && !(hiddenTracks?.has(c.trackId || c.track))).sort((a,b)=> rankOf(a)-rankOf(b))
  for (const c of ordered) {
    const local = (t - c.start)
    if (c.type === 'video') {
      const el = mediaMap.get(c.id) as HTMLVideoElement | undefined
      if (el) {
        const srcTime = sourceTimeAt(c, local)
        await seekVideo(el, srcTime)
        drawClipToCanvas(ctx, c, el, w, h, local, { backgroundMode })
      }
    } else if (c.type === 'image') {
      const el = mediaMap.get(c.id) as HTMLImageElement | undefined
      drawClipToCanvas(ctx, c, el || null, w, h, local, { backgroundMode })
    } else if (c.type === 'effect') {
      drawClipToCanvas(ctx, c, null, w, h, local)
    } else if (c.type === 'text' || c.type === 'caption' || c.type === 'sticker') {
      const scaled = { ...c, fontSize: (c.fontSize || 48) * (w / 1080) }
      drawClipToCanvas(ctx, scaled, null, w, h, local)
    }
  }
}

async function seekVideo(el: HTMLVideoElement, time: number): Promise<void> {
  const t = Math.max(0, Math.min(time, Math.max(0, (el.duration || time) - 0.05)))
  if (Math.abs(el.currentTime - t) < 0.05) return
  await new Promise<void>((resolve) => {
    const done = () => { el.removeEventListener('seeked', done); el.removeEventListener('error', done); resolve() }
    el.addEventListener('seeked', done, { once: true })
    el.addEventListener('error', done, { once: true })
    try { el.currentTime = t } catch { done() }
    setTimeout(done, 300)
  })
}

function sleep(ms:number){ return new Promise(r=>setTimeout(r, ms)) }