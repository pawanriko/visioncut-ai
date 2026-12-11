import { create } from 'zustand'
import { api, apiUrl } from '../api/client'
import type { Clip, EditorState, ProjectAsset, Track } from './types'
import { cloneEdl, computeDuration, defaultEdl, normalizeEdl, uid, normalizeClip } from './utils'

type HistoryState = { past: EditorState[]; future: EditorState[] }

type EditorStore = {
  projectId: string | null
  edl: EditorState
  selectedClipId: string | null
  playhead: number
  playing: boolean
  zoom: number
  panel: string
  saveStatus: 'idle' | 'saving' | 'saved' | 'error'
  edlVersion: number
  history: HistoryState
  loadProject: (projectId: string) => Promise<void>
  setPanel: (p: string) => void
  setPlayhead: (t: number) => void
  setPlaying: (v: boolean) => void
  setZoom: (z: number) => void
  selectClip: (id: string | null) => void
  renameProject: (name: string) => void
  applyEdl: (next: EditorState, pushHistory?: boolean) => void
  updateClip: (clipId: string, patch: Partial<Clip>) => void
  addAsset: (asset: ProjectAsset) => void
  addClip: (trackId: string, clip: Clip) => void
  deleteSelected: () => void
  splitAtPlayhead: () => void
  duplicateSelected: () => void
  addTextClip: () => void
  addCaptionClip: (text: string, start: number, end: number) => void
  applyTemplate: (template: any) => void
  undo: () => void
  redo: () => void
  autosave: () => Promise<void>
  markSaved: () => void
}

let saveTimer: any = null

function hydrateAssetUrls(edl: EditorState, assets: ProjectAsset[]): EditorState {
  const byId = new Map(assets.map(a => [a.id, a]))
  const byKey = new Map(assets.map(a => [a.storage_key, a]))
  for (const t of edl.tracks) {
    for (const c of t.clips) {
      const a = (c.assetId && byId.get(c.assetId)) || (c.storageKey && byKey.get(c.storageKey))
      if (a) {
        c.src = a.url
        if (!c.name) c.name = a.name
      }
    }
  }
  edl.assets = assets
  return edl
}

export const useEditorStore = create<EditorStore>((set, get) => ({
  projectId: null,
  edl: defaultEdl(),
  selectedClipId: null,
  playhead: 0,
  playing: false,
  zoom: 40,
  panel: 'media',
  saveStatus: 'idle',
  edlVersion: 1,
  history: { past: [], future: [] },

  loadProject: async (projectId: string) => {
    const data = await api<{ project: any }>(`/api/projects/${projectId}/`)
    let edl = normalizeEdl(data.project.edl || {}, data.project.name)
    edl.name = data.project.name || edl.name
    edl.aspect_ratio = data.project.aspect_ratio || edl.aspect_ratio
    // hydrate asset URLs from server (presigned/local URLs may change)
    try {
      const ar = await api<{assets:any[]}>(`/api/projects/assets/?project_id=${projectId}`)
      const assets = (ar.assets || []).map((a:any)=>({id:a.id,type:a.type,name:a.name,url:apiUrl(a.url||''),storage_key:a.storage_key,duration_seconds:a.duration_seconds,width:a.width,height:a.height}))
      edl = hydrateAssetUrls(edl, assets)
    } catch {}
    set({ projectId, edl, edlVersion: data.project.edl_version || 1, selectedClipId: null, playhead: 0, playing: false, history: { past: [], future: [] }, saveStatus: 'saved' })
  },

  setPanel: (p) => set((s) => ({ panel: s.panel === p ? '' : p })),
  setPlayhead: (t) => set({ playhead: Math.max(0, t) }),
  setPlaying: (v) => set({ playing: v }),
  setZoom: (z) => set({ zoom: Math.min(200, Math.max(10, z)) }),
  selectClip: (id) => set({ selectedClipId: id }),

  renameProject: (name) => {
    const { edl } = get()
    const next = { ...edl, name }
    get().applyEdl(next)
  },

  applyEdl: (next, pushHistory = true) => {
    const prev = get().edl
    next.duration_seconds = computeDuration(next.tracks)
    if (pushHistory) {
      const past = [...get().history.past, cloneEdl(prev)].slice(-50)
      set({ edl: next, history: { past, future: [] }, saveStatus: 'saving' })
    } else {
      set({ edl: next, saveStatus: 'saving' })
    }
    if (saveTimer) clearTimeout(saveTimer)
    saveTimer = setTimeout(() => { get().autosave().catch(() => set({ saveStatus: 'error' })) }, 800)
  },

  updateClip: (clipId, patch) => {
    const edl = cloneEdl(get().edl)
    for (const t of edl.tracks) {
      const c = t.clips.find(x => x.id === clipId)
      if (c) {
        Object.assign(c, patch)
        // Keep timeline duration consistent with source/speed when speed changes.
        if (patch.speed != null) {
          const speed = Number(c.speed) || 1
          const srcDur = Math.max(0.1, (Number(c.sourceEnd ?? 0) - Number(c.sourceStart ?? 0)) || (c.end - c.start))
          if (c.type === 'video' || c.type === 'audio') {
            c.end = c.start + srcDur / Math.max(0.1, speed)
          }
        }
        if (c.end <= c.start) c.end = c.start + 0.1
      }
    }
    get().applyEdl(edl)
  },

  addAsset: (asset) => {
    const edl = cloneEdl(get().edl)
    if (!edl.assets.find(a => a.id === asset.id)) edl.assets.push(asset)
    get().applyEdl(edl)
  },

  addClip: (trackId, clip) => {
    const edl = cloneEdl(get().edl)
    const track = edl.tracks.find(t => t.id === trackId) || edl.tracks.find(t => t.kind === (clip.type === 'audio' ? 'audio' : 'video'))
    if (!track) return
    track.clips.push(clip)
    get().applyEdl(edl)
    set({ selectedClipId: clip.id })
  },

  deleteSelected: () => {
    const id = get().selectedClipId
    if (!id) return
    const edl = cloneEdl(get().edl)
    for (const t of edl.tracks) t.clips = t.clips.filter(c => c.id !== id)
    set({ selectedClipId: null })
    get().applyEdl(edl)
  },

  splitAtPlayhead: () => {
    const { edl, playhead, selectedClipId } = get()
    const next = cloneEdl(edl)
    // Prefer the selected clip when playhead is inside it; otherwise split the clip under playhead.
    const findSplittable = (onlySelected: boolean) => {
      for (const t of next.tracks) {
        const idx = t.clips.findIndex(c => {
          const inside = playhead > c.start + 0.05 && playhead < c.end - 0.05
          if (!inside) return false
          return onlySelected ? c.id === selectedClipId : true
        })
        if (idx >= 0) return { t, idx }
      }
      return null
    }
    const found = (selectedClipId ? findSplittable(true) : null) || findSplittable(false)
    if (found) {
      const { t, idx } = found
      const c = t.clips[idx]
      const right: Clip = { ...c, id: uid('clip'), start: playhead, sourceStart: (c.sourceStart || 0) + (playhead - c.start) * (c.speed || 1) }
      const left: Clip = { ...c, end: playhead, sourceEnd: (c.sourceStart || 0) + (playhead - c.start) * (c.speed || 1) }
      t.clips.splice(idx, 1, left, right)
      get().applyEdl(next)
      set({ selectedClipId: right.id })
    }
  },

  duplicateSelected: () => {
    const { edl, selectedClipId } = get()
    if (!selectedClipId) return
    const next = cloneEdl(edl)
    for (const t of next.tracks) {
      const c = t.clips.find(x => x.id === selectedClipId)
      if (c) {
        const dur = c.end - c.start
        const copy = { ...c, id: uid('clip'), start: c.end, end: c.end + dur, name: c.name + ' copy' }
        t.clips.push(copy)
        get().applyEdl(next)
        set({ selectedClipId: copy.id })
        return
      }
    }
  },

  addTextClip: () => {
    const { edl, playhead } = get()
    const clip: Clip = normalizeClip({ id: uid('clip'), type: 'text', track: 'V2', name: 'Text', start: playhead, end: playhead + 4, text: 'New text', fontFamily: 'Inter', fontSize: 56, color: '#f5f5f5', x: 0, y: 0, scale: 1, opacity: 1, rotation: 0, speed: 1, volume: 1 }, 'V2')
    get().addClip('V2', clip)
  },

  addCaptionClip: (text, start, end) => {
    const clip: Clip = normalizeClip({ id: uid('cap'), type: 'caption', track: 'V2', name: 'Caption', start, end, text, fontFamily: 'Inter', fontSize: 42, color: '#f5f5f5', background: '#000000', x: 0, y: 300, scale: 1, opacity: 1, rotation: 0, speed: 1, volume: 1 }, 'V2')
    get().addClip('V2', clip)
  },

  applyTemplate: (template) => {
    const edl = cloneEdl(get().edl)
    for (const t of edl.tracks) {
      for (const c of t.clips) {
        if (c.type === 'text' || c.type === 'caption') {
          if (template.text?.fontFamily) c.fontFamily = template.text.fontFamily
          if (template.text?.color) c.color = template.text.color
          if (template.caption?.background) c.background = template.caption.background
          if (template.caption?.fontSize) c.fontSize = template.caption.fontSize
        }
        if (c.type === 'video' || c.type === 'image') {
          if (template.filter) { c.filter = template.filter; c.filterIntensity = template.filterIntensity ?? 100 }
          if (template.transition) { c.transition = template.transition; c.transitionDuration = template.transitionDuration ?? 0.5 }
        }
      }
    }
    ;(edl as any).templateId = template.id
    ;(edl as any).templateName = template.name
    get().applyEdl(edl)
  },

  undo: () => {
    const { history, edl } = get()
    if (!history.past.length) return
    const prev = history.past[history.past.length - 1]
    const past = history.past.slice(0, -1)
    const future = [cloneEdl(edl), ...history.future].slice(0, 50)
    set({ edl: prev, history: { past, future }, saveStatus: 'saving' })
    if (saveTimer) clearTimeout(saveTimer)
    saveTimer = setTimeout(() => { get().autosave().catch(() => set({ saveStatus: 'error' })) }, 800)
  },

  redo: () => {
    const { history, edl } = get()
    if (!history.future.length) return
    const next = history.future[0]
    const future = history.future.slice(1)
    const past = [...history.past, cloneEdl(edl)].slice(-50)
    set({ edl: next, history: { past, future }, saveStatus: 'saving' })
    if (saveTimer) clearTimeout(saveTimer)
    saveTimer = setTimeout(() => { get().autosave().catch(() => set({ saveStatus: 'error' })) }, 800)
  },

  autosave: async () => {
    const { projectId, edl, edlVersion } = get()
    if (!projectId) return
    try {
      const res = await api<{ ok: boolean; edl_version: number }>(`/api/projects/${projectId}/autosave/`, { method: 'POST', body: JSON.stringify({ edl, edl_version: edlVersion }) })
      set({ edlVersion: res.edl_version, saveStatus: 'saved' })
    } catch (e: any) {
      if (e?.data?.current_version) {
        const ver = e.data.current_version
        const res = await api<{ ok: boolean; edl_version: number }>(`/api/projects/${projectId}/autosave/`, { method: 'POST', body: JSON.stringify({ edl, edl_version: ver }) })
        set({ edlVersion: res.edl_version, saveStatus: 'saved' })
        return
      }
      set({ saveStatus: 'error' })
      throw e
    }
  },
  markSaved: () => set({ saveStatus: 'saved' }),
}))