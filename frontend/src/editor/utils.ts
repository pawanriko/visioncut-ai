import type { Clip, EditorState, Track } from './types'

export function uid(prefix = 'id'): string {
  return `${prefix}_${Math.random().toString(36).slice(2, 10)}${Date.now().toString(36).slice(-4)}`
}

export function defaultEdl(aspect: '16:9'|'9:16'|'1:1' = '16:9', name = 'Untitled project'): EditorState {
  const dims = aspect === '9:16' ? {w:1080,h:1920} : aspect === '1:1' ? {w:1080,h:1080} : {w:1920,h:1080}
  return {
    version: 1,
    name,
    aspect_ratio: aspect,
    width: dims.w,
    height: dims.h,
    fps: 30,
    duration_seconds: 0,
    tracks: [
      { id: 'V2', kind: 'video', label: 'Video 2 (overlays, stickers, text)', clips: [] },
      { id: 'V1', kind: 'video', label: 'Video 1 (main clips)', clips: [] },
      { id: 'A1', kind: 'audio', label: 'Audio 1 (music, voiceover)', clips: [] },
      { id: 'A2', kind: 'audio', label: 'Audio 2 (SFX)', clips: [] },
    ],
    assets: [],
  }
}

export function normalizeEdl(raw: any, fallbackName='Untitled project'): EditorState {
  const base = defaultEdl((raw?.aspect_ratio as any) || '16:9', raw?.name || fallbackName)
  const edl: EditorState = {
    ...base,
    ...raw,
    name: raw?.name || fallbackName,
    aspect_ratio: (raw?.aspect_ratio || base.aspect_ratio),
    width: Number(raw?.width || base.width),
    height: Number(raw?.height || base.height),
    fps: Number(raw?.fps || 30),
    duration_seconds: Number(raw?.duration_seconds || 0),
    tracks: Array.isArray(raw?.tracks) && raw.tracks.length ? raw.tracks.map((t: any) => normalizeTrack(t)) : base.tracks,
    assets: Array.isArray(raw?.assets) ? raw.assets : [],
  }
  // ensure required tracks exist
  for (const bt of base.tracks) {
    if (!edl.tracks.find(t => t.id === bt.id)) edl.tracks.push(bt)
  }
  edl.tracks = ['V2','V1','A1','A2'].map(id => edl.tracks.find(t=>t.id===id)!).filter(Boolean) as Track[]
  return edl
}

function normalizeTrack(t: any): Track {
  return {
    id: String(t?.id || uid('trk')),
    kind: t?.kind === 'audio' ? 'audio' : 'video',
    label: String(t?.label || t?.id || 'Track'),
    muted: Boolean(t?.muted), solo: Boolean(t?.solo), hidden: Boolean(t?.hidden),
    clips: Array.isArray(t?.clips) ? t.clips.map((c: any) => normalizeClip(c, String(t?.id||'V1'))) : [],
  }
}

export function normalizeClip(c: any, track='V1'): Clip {
  const start = Number(c?.start || 0)
  const end = Math.max(start + 0.1, Number(c?.end ?? (start + 5)))
  return {
    id: String(c?.id || uid('clip')),
    type: (c?.type || 'video') as Clip['type'],
    track: String(c?.track || track),
    name: String(c?.name || 'Clip'),
    start,
    end,
    sourceStart: Number(c?.sourceStart ?? c?.source_start ?? 0),
    sourceEnd: Number(c?.sourceEnd ?? c?.source_end ?? (end-start)),
    assetId: c?.assetId || c?.asset_id,
    storageKey: c?.storageKey || c?.storage_key,
    src: c?.src || c?.url,
    x: Number(c?.x ?? 0), y: Number(c?.y ?? 0),
    scale: Number(c?.scale ?? 1), opacity: Number(c?.opacity ?? 1), rotation: Number(c?.rotation ?? 0),
    speed: Number(c?.speed ?? 1), volume: Number(c?.volume ?? 1),
    fadeIn: Number(c?.fadeIn ?? c?.fade_in ?? 0), fadeOut: Number(c?.fadeOut ?? c?.fade_out ?? 0),
    blendMode: c?.blendMode || c?.blend_mode || 'source-over',
    strokeWidth: Number(c?.strokeWidth ?? c?.stroke_width ?? 0), strokeColor: c?.strokeColor || c?.stroke_color || '#000000', shadow: Boolean(c?.shadow),
    text: c?.text, fontFamily: c?.fontFamily || c?.font_family, fontSize: Number(c?.fontSize || c?.font_size || 48),
    color: c?.color || '#f5f5f5', background: c?.background || 'transparent',
    filter: c?.filter || 'none', filterIntensity: Number(c?.filterIntensity ?? c?.filter_intensity ?? 100),
    brightness: Number(c?.brightness ?? 0), contrast: Number(c?.contrast ?? 0), saturation: Number(c?.saturation ?? 0),
    lift: Number(c?.lift ?? 0), gamma: Number(c?.gamma ?? 0), gain: Number(c?.gain ?? 0), temperature: Number(c?.temperature ?? 0),
    transition: c?.transition || 'cut', transitionDuration: Number(c?.transitionDuration ?? c?.transition_duration ?? 0.5),
    textAnimation: c?.textAnimation || c?.text_animation || 'none', textAnimationDuration: Number(c?.textAnimationDuration ?? c?.text_animation_duration ?? 0.6),
    effectName: c?.effectName || c?.effect_name || '',
    chromaKey: Boolean(c?.chromaKey ?? c?.chroma_key), chromaColor: c?.chromaColor || c?.chroma_color || '#00ff00', chromaSimilarity: Number(c?.chromaSimilarity ?? c?.chroma_similarity ?? 0.35),
    maskType: c?.maskType || c?.mask_type || 'none', maskSize: Number(c?.maskSize ?? c?.mask_size ?? 80),
    speedMode: c?.speedMode || c?.speed_mode || 'constant',
    keyframes: Array.isArray(c?.keyframes) ? c.keyframes.map((k:any)=>({t:Number(k.t||0), x:k.x!=null?Number(k.x):undefined, y:k.y!=null?Number(k.y):undefined, scale:k.scale!=null?Number(k.scale):undefined, opacity:k.opacity!=null?Number(k.opacity):undefined, rotation:k.rotation!=null?Number(k.rotation):undefined})) : undefined,
  }
}

export function computeDuration(tracks: Track[]): number {
  let max = 0
  for (const t of tracks) for (const c of t.clips) max = Math.max(max, Number(c.end) || 0)
  return max
}

export function cloneEdl(edl: EditorState): EditorState {
  return JSON.parse(JSON.stringify(edl))
}
