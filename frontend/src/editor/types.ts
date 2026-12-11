export type TrackKind = 'video' | 'audio'
export type ClipType = 'video' | 'image' | 'audio' | 'text' | 'caption' | 'sticker' | 'effect'

export type Clip = {
  id: string
  type: ClipType
  track: string
  name: string
  start: number
  end: number
  sourceStart?: number
  sourceEnd?: number
  assetId?: string
  storageKey?: string
  src?: string
  // transform
  x: number
  y: number
  scale: number
  opacity: number
  rotation: number
  speed: number
  volume: number
  // audio fades (seconds, 0 = none)
  fadeIn?: number
  fadeOut?: number
  // blend mode for overlay compositing (CapCut-style)
  blendMode?: string
  // text stroke + shadow
  strokeWidth?: number
  strokeColor?: string
  shadow?: boolean
  // text/caption
  text?: string
  fontFamily?: string
  fontSize?: number
  color?: string
  background?: string
  // filter/effect
  filter?: string
  filterIntensity?: number
  // adjustment sliders (-100..100) layered on top of the filter preset
  brightness?: number
  contrast?: number
  saturation?: number
  // DaVinci-style color wheels (-100..100)
  lift?: number
  gamma?: number
  gain?: number
  temperature?: number
  transition?: string
  transitionDuration?: number
  // text/caption entrance animation
  textAnimation?: string
  textAnimationDuration?: number
  // VFX overlay clips (type === 'effect')
  effectName?: string
  // chroma key (green screen)
  chromaKey?: boolean
  chromaColor?: string
  chromaSimilarity?: number
  // shape mask applied to the clip image
  maskType?: string
  maskSize?: number
  // speed ramp preset curve (multiplies base speed over the clip)
  speedMode?: string
  // keyframes (time is seconds relative to clip start)
  keyframes?: { t: number; x?: number; y?: number; scale?: number; opacity?: number; rotation?: number }[]
}

export type Track = { id: string; kind: TrackKind; label: string; clips: Clip[]; muted?: boolean; solo?: boolean; hidden?: boolean }

export type ProjectAsset = {
  id: string
  type: 'video' | 'image' | 'audio'
  name: string
  url: string
  storage_key: string
  duration_seconds: number
  width?: number
  height?: number
}

export type EditorState = {
  version: number
  name: string
  aspect_ratio: '16:9' | '9:16' | '1:1'
  width: number
  height: number
  fps: number
  duration_seconds: number
  /** Canvas fill behind fitted media: 'black' or 'blur' (blurred cover fill). */
  backgroundMode?: string
  /** Timeline markers (seconds), shown as pins on the ruler. */
  markers?: { id: string; t: number; color: string; label: string }[]
  tracks: Track[]
  assets: ProjectAsset[]
}
