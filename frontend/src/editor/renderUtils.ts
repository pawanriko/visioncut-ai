import type { Clip } from '../editor/types'

export function clipTransformAt(clip: Clip, localTime: number) {
  const base = { x: clip.x || 0, y: clip.y || 0, scale: clip.scale ?? 1, opacity: clip.opacity ?? 1, rotation: clip.rotation || 0 }
  const kfs = (clip.keyframes || []).slice().sort((a,b)=>a.t-b.t)
  if (!kfs.length) return base
  const t = Math.max(0, localTime)
  const first = kfs[0]
  if (t <= first.t) return { ...base, ...pick(first) }
  for (let i=0;i<kfs.length-1;i++) {
    const a = kfs[i], b = kfs[i+1]
    if (t >= a.t && t <= b.t) {
      const span = Math.max(0.0001, b.t - a.t)
      const p = (t - a.t) / span
      return {
        x: lerp(def(a.x, base.x), def(b.x, base.x), p),
        y: lerp(def(a.y, base.y), def(b.y, base.y), p),
        scale: lerp(def(a.scale, base.scale), def(b.scale, base.scale), p),
        opacity: lerp(def(a.opacity, base.opacity), def(b.opacity, base.opacity), p),
        rotation: lerp(def(a.rotation, base.rotation), def(b.rotation, base.rotation), p),
      }
    }
  }
  const last = kfs[kfs.length-1]
  return { ...base, ...pick(last) }
}

function pick(k: any) {
  const o: any = {}
  if (k.x != null) o.x = k.x
  if (k.y != null) o.y = k.y
  if (k.scale != null) o.scale = k.scale
  if (k.opacity != null) o.opacity = k.opacity
  if (k.rotation != null) o.rotation = k.rotation
  return o
}
function def(v:any, d:number){ return v==null?d:Number(v) }
function lerp(a:number,b:number,p:number){ return a + (b-a)*p }

export function filterToCanvas(filter?: string, intensity: number = 100): string {
  const amt = Math.max(0, Math.min(100, intensity)) / 100
  switch ((filter||'none').toLowerCase()) {
    case 'cinematic': return `contrast(${1+0.2*amt}) saturate(${1-0.1*amt}) brightness(${1-0.05*amt})`
    case 'warm': return `sepia(${0.25*amt}) saturate(${1+0.2*amt}) brightness(${1+0.03*amt})`
    case 'cool': return `saturate(${1-0.05*amt}) brightness(${1+0.02*amt}) hue-rotate(${(-15*amt)}deg)`
    case 'vintage': return `sepia(${0.45*amt}) contrast(${1-0.05*amt}) saturate(${1-0.2*amt})`
    case 'black & white':
    case 'bw': return `grayscale(${1*amt}) contrast(${1+0.1*amt})`
    case 'vivid': return `saturate(${1+0.5*amt}) contrast(${1+0.1*amt})`
    case 'contrast': return `contrast(${1+0.35*amt}) saturate(${1+0.05*amt})`
    default: return 'none'
  }
}

export function transitionAlpha(clip: Clip, localTime: number, clipDuration: number): number {
  const t = (clip.transition || 'cut').toLowerCase()
  const d = Math.max(0, Math.min(clipDuration / 2, Number(clip.transitionDuration ?? 0.5)))
  if (t === 'cut' || t === 'none' || t === '' || d <= 0) return 1
  if (localTime < d) return clamp01(localTime / d)
  if (localTime > clipDuration - d) return clamp01((clipDuration - localTime) / d)
  return 1
}
function clamp01(n:number){ return Math.max(0, Math.min(1, n)) }
