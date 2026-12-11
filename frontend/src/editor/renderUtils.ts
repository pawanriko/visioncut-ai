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

export function filterToCanvas(filter?: string, intensity: number = 100, adj?: { brightness?: number; contrast?: number; saturation?: number; lift?: number; gamma?: number; gain?: number; temperature?: number }): string {
  const amt = Math.max(0, Math.min(100, intensity)) / 100
  let base = 'none'
  switch ((filter||'none').toLowerCase()) {
    case 'cinematic': base = `contrast(${1+0.2*amt}) saturate(${1-0.1*amt}) brightness(${1-0.05*amt})`; break
    case 'warm': base = `sepia(${0.25*amt}) saturate(${1+0.2*amt}) brightness(${1+0.03*amt})`; break
    case 'cool': base = `saturate(${1-0.05*amt}) brightness(${1+0.02*amt}) hue-rotate(${(-15*amt)}deg)`; break
    case 'vintage': base = `sepia(${0.45*amt}) contrast(${1-0.05*amt}) saturate(${1-0.2*amt})`; break
    case 'black & white':
    case 'bw': base = `grayscale(${1*amt}) contrast(${1+0.1*amt})`; break
    case 'vivid': base = `saturate(${1+0.5*amt}) contrast(${1+0.1*amt})`; break
    case 'contrast': base = `contrast(${1+0.35*amt}) saturate(${1+0.05*amt})`; break
    case 'golden': base = `sepia(${0.35*amt}) saturate(${1+0.25*amt}) brightness(${1+0.08*amt})`; break
    case 'noir': base = `grayscale(${1*amt}) contrast(${1+0.45*amt}) brightness(${1-0.08*amt})`; break
    case 'pastel': base = `saturate(${1-0.35*amt}) brightness(${1+0.12*amt}) contrast(${1-0.1*amt})`; break
    case 'cyberpunk': base = `saturate(${1+0.6*amt}) contrast(${1+0.15*amt}) hue-rotate(${20*amt}deg)`; break
    case 'dreamy': base = `brightness(${1+0.15*amt}) contrast(${1-0.18*amt}) saturate(${1+0.1*amt})`; break
    case 'retro': base = `sepia(${0.3*amt}) hue-rotate(${(-25*amt)}deg) saturate(${1-0.15*amt})`; break
    case 'mono': base = `grayscale(${1*amt})`; break
    case 'sharpen': base = `contrast(${1+0.25*amt}) brightness(${1+0.03*amt}) saturate(${1+0.1*amt})`; break
  }
  const parts: string[] = []
  if (base !== 'none') parts.push(base)
  // Color wheels combine into effective brightness/contrast/saturation:
  // lift raises shadows/brightness, gamma shifts midtone contrast, gain
  // lifts highlights + colour intensity (browser approximation of wheels).
  const lift = Number(adj?.lift ?? 0), gamma = Number(adj?.gamma ?? 0), gainW = Number(adj?.gain ?? 0)
  const b = Number(adj?.brightness ?? 0) + lift * 0.5 + gainW * 0.2
  const c = Number(adj?.contrast ?? 0) - gamma * 0.35 + gainW * 0.1
  const s = Number(adj?.saturation ?? 0) + gainW * 0.3
  if (b) parts.push(`brightness(${1 + b / 100})`)
  if (c) parts.push(`contrast(${1 + c / 100})`)
  if (s) parts.push(`saturate(${1 + s / 100})`)
  const temp = Number(adj?.temperature ?? 0)
  if (temp > 0) parts.push(`sepia(${temp * 0.004})`, `saturate(${1 + temp * 0.002})`)
  else if (temp < 0) parts.push(`hue-rotate(${temp * 0.15}deg)`, `saturate(${1 + temp * 0.001})`)
  return parts.length ? parts.join(' ') : 'none'
}

/** Edge progress (0..1) for clip-edge transitions, used by zoom/slide/wipe. */
export function transitionEdge(clip: Clip, localTime: number, clipDuration: number): number {
  const t = (clip.transition || 'cut').toLowerCase()
  const d = Math.max(0, Math.min(clipDuration / 2, Number(clip.transitionDuration ?? 0.5)))
  if (t === 'cut' || t === 'none' || t === '' || d <= 0) return 1
  const pin = clamp01(localTime / d)
  const pout = clamp01((clipDuration - localTime) / d)
  return Math.min(pin, pout)
}

export function clamp01(n: number): number { return Math.max(0, Math.min(1, n)) }
export function easeOutCubic(p: number): number { const x = clamp01(p); return 1 - Math.pow(1 - x, 3) }
export function easeOutBack(p: number): number {
  const x = clamp01(p); const c1 = 1.70158; const c3 = c1 + 1
  return 1 + c3 * Math.pow(x - 1, 3) + c1 * Math.pow(x - 1, 2)
}
export function easeOutBounce(p: number): number {
  let x = clamp01(p)
  const n1 = 7.5625, d1 = 2.75
  if (x < 1 / d1) return n1 * x * x
  if (x < 2 / d1) return n1 * (x -= 1.5 / d1) * x + 0.75
  if (x < 2.5 / d1) return n1 * (x -= 2.25 / d1) * x + 0.9375
  return n1 * (x -= 2.625 / d1) * x + 0.984375
}

/** Speed multiplier curve for a clip at local progress 0..1 (speed ramps). */
export function speedCurveAt(clip: Clip, progress: number): number {
  const p = clamp01(progress)
  switch ((clip.speedMode || 'constant').toLowerCase()) {
    case 'ramp-in': return 0.5 + 1.5 * p * p
    case 'ramp-out': return 2 - 1.5 * (1 - Math.pow(1 - p, 2))
    case 'slow-fast': {
      const t = clamp01((p - 0.35) / 0.2)
      const smooth = t * t * (3 - 2 * t)
      return 0.4 + 1.4 * smooth
    }
    default: return 1
  }
}

/** Source time (seconds) for a clip-local time, integrating the speed curve. */
export function sourceTimeAt(clip: Clip, localTime: number): number {
  const baseSpeed = clip.speed && clip.speed > 0 ? clip.speed : 1
  const dur = Math.max(0.0001, clip.end - clip.start)
  const local = Math.max(0, Math.min(localTime, dur))
  const steps = 100
  let integral = 0
  const step = local / steps
  for (let i = 0; i < steps; i++) {
    const mid = (i + 0.5) * step
    integral += speedCurveAt(clip, mid / dur) * step
  }
  const t = (clip.sourceStart || 0) + integral * baseSpeed
  const maxSrc = clip.sourceEnd ?? ((clip.sourceStart || 0) + (clip.end - clip.start) * baseSpeed)
  return Math.min(maxSrc, t)
}

export function transitionAlpha(clip: Clip, localTime: number, clipDuration: number): number {
  const t = (clip.transition || 'cut').toLowerCase()
  const d = Math.max(0, Math.min(clipDuration / 2, Number(clip.transitionDuration ?? 0.5)))
  if (t === 'cut' || t === 'none' || t === '' || d <= 0) return 1
  if (localTime < d) return clamp01(localTime / d)
  if (localTime > clipDuration - d) return clamp01((clipDuration - localTime) / d)
  return 1
}
