import type { Clip } from './types'
import { clipTransformAt, filterToCanvas, transitionAlpha, transitionEdge, clamp01, easeOutCubic, easeOutBack, easeOutBounce } from './renderUtils'

const BLEND_OPS: Record<string, GlobalCompositeOperation> = {
  'source-over': 'source-over', normal: 'source-over', multiply: 'multiply', screen: 'screen',
  overlay: 'overlay', 'soft-light': 'soft-light', 'hard-light': 'hard-light', difference: 'difference',
}

export function drawClipToCanvas(ctx: CanvasRenderingContext2D, clip: Clip, mediaEl: HTMLVideoElement | HTMLImageElement | null, w: number, h: number, localTime?: number, opts?: { backgroundMode?: string }) {
  const t = localTime ?? 0
  const dur = Math.max(0.0001, (clip.end - clip.start))

  // VFX overlays are full-frame effects: they ignore clip transform and are
  // drawn in canvas space (grain/vignette/light-leak/particles/spotlight).
  if (clip.type === 'effect') {
    drawEffect(ctx, clip.effectName || 'vignette', w, h, t, clip.opacity ?? 1)
    return
  }

  ctx.save()
  const tr = clipTransformAt(clip, t)
  const ta = transitionAlpha(clip, t, dur)
  const edge = transitionEdge(clip, t, dur)
  const trans = (clip.transition || 'cut').toLowerCase()

  // Text entrance animations adjust alpha/scale/offset before drawing.
  let animAlpha = 1, animScale = 1, animOffY = 0, visibleText: string | null = null
  if (clip.type === 'text' || clip.type === 'caption' || clip.type === 'sticker') {
    const anim = (clip.textAnimation || 'none').toLowerCase()
    const adur = Math.max(0.05, Number(clip.textAnimationDuration ?? 0.6))
    const p = clamp01(t / adur)
    if (anim === 'fade') animAlpha = p
    else if (anim === 'pop') { animScale = Math.max(0.01, easeOutBack(p)); animAlpha = clamp01(p * 1.5) }
    else if (anim === 'slide-up') { animOffY = (1 - easeOutCubic(p)) * 60; animAlpha = p }
    else if (anim === 'bounce') { animScale = Math.max(0.01, easeOutBounce(p)); animAlpha = clamp01(p * 2) }
    else if (anim === 'typewriter') {
      const full = clip.text || ''
      const chars = Math.floor(full.length * clamp01(t / Math.max(0.2, Math.min(dur * 0.85, full.length * 0.055))))
      visibleText = full.slice(0, chars)
    }
  }

  // Transition movements at clip edges (zoom in/out, slide).
  let transScale = 1, transOffX = 0
  if (trans === 'zoom') transScale = 0.82 + 0.18 * edge
  else if (trans === 'slide') transOffX = (1 - edge) * w * 0.12

  ctx.globalAlpha = (tr.opacity ?? 1) * ta * animAlpha
  ctx.globalCompositeOperation = BLEND_OPS[(clip.blendMode || 'source-over').toLowerCase()] || 'source-over'
  const cx = w/2 + (tr.x || 0) + transOffX
  const cy = h/2 + (tr.y || 0) + animOffY
  ctx.translate(cx, cy)
  ctx.rotate(((tr.rotation || 0) * Math.PI) / 180)
  const scale = (tr.scale || 1) * animScale * transScale
  ctx.scale(scale, scale)
  if (clip.type === 'video' || clip.type === 'image') {
    if (mediaEl) {
      const iw = (mediaEl as any).videoWidth || (mediaEl as any).naturalWidth || w
      const ih = (mediaEl as any).videoHeight || (mediaEl as any).naturalHeight || h
      const fit = Math.min(w/iw, h/ih)
      const dw = iw*fit, dh = ih*fit
      if (opts?.backgroundMode === 'blur') {
        // Blurred cover fill behind the contained media (CapCut-style).
        const cover = Math.max(w/iw, h/ih)
        ctx.save()
        ctx.filter = `blur(36px) brightness(0.65)`
        ctx.drawImage(mediaEl as any, -(iw*cover)/2, -(ih*cover)/2, iw*cover, ih*cover)
        ctx.restore()
        ctx.filter = 'none'
      }
      ctx.save()
      if (trans === 'wipe') {
        // Reveal width grows from the left edge during in/out transitions.
        ctx.beginPath()
        ctx.rect(-dw/2, -dh/2, dw * Math.max(0.001, edge), dh)
        ctx.clip()
      }
      // Shape masks (rect / circle / diagonal linear reveal).
      const maskType = (clip.maskType || 'none').toLowerCase()
      if (maskType !== 'none') {
        const ms = Math.max(0.02, Math.min(1, (clip.maskSize ?? 80) / 100))
        ctx.beginPath()
        if (maskType === 'circle') {
          ctx.ellipse(0, 0, (dw * ms) / 2, (dh * ms) / 2, 0, 0, Math.PI * 2)
        } else if (maskType === 'linear') {
          const x1 = -dw / 2 + dw * ms
          ctx.moveTo(-dw / 2, -dh / 2)
          ctx.lineTo(x1, -dh / 2)
          ctx.lineTo(x1 - dh * 0.35, dh / 2)
          ctx.lineTo(-dw / 2, dh / 2)
          ctx.closePath()
        } else {
          ctx.rect((-dw * ms) / 2, (-dh * ms) / 2, dw * ms, dh * ms)
        }
        ctx.clip()
      }
      const filterStr = filterToCanvas(clip.filter, clip.filterIntensity ?? 100, clip)
      const drawnChroma = clip.chromaKey ? drawWithChromaKey(ctx, mediaEl as any, dw, dh, clip, filterStr) : false
      if (!drawnChroma) {
        ctx.filter = filterStr
        ctx.drawImage(mediaEl as any, -dw/2, -dh/2, dw, dh)
        ctx.filter = 'none'
      }
      ctx.restore()
    }
  } else if (clip.type === 'text' || clip.type === 'caption' || clip.type === 'sticker') {
    const text = visibleText ?? (clip.text || '')
    const fontSize = clip.fontSize || 48
    ctx.font = `600 ${fontSize}px ${clip.fontFamily || 'Inter, sans-serif'}`
    ctx.textAlign = 'center'
    ctx.textBaseline = 'middle'
    const metrics = ctx.measureText(text)
    const padX = 18, padY = 10
    const bw = metrics.width + padX*2
    const bh = fontSize + padY*2
    if (clip.background && clip.background !== 'transparent') {
      ctx.fillStyle = clip.background
      roundRect(ctx, -bw/2, -bh/2, bw, bh, 8)
      ctx.fill()
    }
    if (clip.shadow) {
      ctx.shadowColor = 'rgba(0,0,0,0.65)'
      ctx.shadowBlur = 10
      ctx.shadowOffsetY = 4
    }
    if ((clip.strokeWidth ?? 0) > 0) {
      ctx.lineWidth = clip.strokeWidth as number
      ctx.strokeStyle = clip.strokeColor || '#000000'
      ctx.lineJoin = 'round'
      ctx.strokeText(text, 0, 0)
    }
    ctx.fillStyle = clip.color || '#f5f5f5'
    ctx.fillText(text, 0, 0)
    ctx.shadowColor = 'transparent'
    ctx.shadowBlur = 0
    ctx.shadowOffsetY = 0
    // Typewriter caret while typing.
    if (visibleText !== null && t < dur * 0.85) {
      ctx.fillRect(metrics.width/2 + 2, -fontSize/2, 3, fontSize)
    }
  }
  ctx.restore()
}

const chromaTmp: HTMLCanvasElement | null = typeof document !== 'undefined' ? document.createElement('canvas') : null

function drawWithChromaKey(ctx: CanvasRenderingContext2D, mediaEl: any, dw: number, dh: number, clip: Clip, filterStr: string): boolean {
  if (!chromaTmp) return false
  const tw = Math.max(2, Math.round(dw)), th = Math.max(2, Math.round(dh))
  if (chromaTmp.width !== tw) chromaTmp.width = tw
  if (chromaTmp.height !== th) chromaTmp.height = th
  const cctx = chromaTmp.getContext('2d', { willReadFrequently: true })
  if (!cctx) return false
  cctx.clearRect(0, 0, tw, th)
  cctx.filter = filterStr
  cctx.drawImage(mediaEl, 0, 0, tw, th)
  cctx.filter = 'none'
  let img: ImageData
  try { img = cctx.getImageData(0, 0, tw, th) } catch { return false }
  const hex = (clip.chromaColor || '#00ff00').replace('#', '')
  const kr = parseInt(hex.slice(0, 2) || '00', 16), kg = parseInt(hex.slice(2, 4) || 'ff', 16), kb = parseInt(hex.slice(4, 6) || '00', 16)
  const sim = Math.max(0.02, Math.min(1, clip.chromaSimilarity ?? 0.35))
  const inner = sim * 180, outer = sim * 320 + 40
  const data = img.data
  for (let i = 0; i < data.length; i += 4) {
    const dr = data[i] - kr, dg = data[i + 1] - kg, db = data[i + 2] - kb
    const dist = Math.sqrt(dr * dr + dg * dg + db * db)
    if (dist < inner) data[i + 3] = 0
    else if (dist < outer) data[i + 3] = Math.round(data[i + 3] * (dist - inner) / (outer - inner))
  }
  cctx.putImageData(img, 0, 0)
  ctx.drawImage(chromaTmp, -dw / 2, -dh / 2, dw, dh)
  return true
}

function hash01(n: number): number {
  const x = Math.sin(n * 127.1 + 311.7) * 43758.5453
  return x - Math.floor(x)
}

function drawEffect(ctx: CanvasRenderingContext2D, name: string, w: number, h: number, t: number, opacity: number) {
  ctx.save()
  ctx.globalAlpha = Math.max(0, Math.min(1, opacity))
  if (name === 'grain') {
    const cols = Math.max(60, Math.floor(w / 6)), rows = Math.max(34, Math.floor(h / 6))
    const cw = w / cols, ch = h / rows
    const frame = Math.floor(t * 12)
    for (let y = 0; y < rows; y++) {
      for (let x = 0; x < cols; x++) {
        const v = Math.floor(hash01((frame * 7919 + y * 131 + x * 17)) * 255)
        ctx.fillStyle = `rgba(${v},${v},${v},0.13)`
        ctx.fillRect(x * cw, y * ch, cw + 1, ch + 1)
      }
    }
  } else if (name === 'vignette') {
    const g = ctx.createRadialGradient(w/2, h/2, Math.min(w, h) * 0.35, w/2, h/2, Math.max(w, h) * 0.75)
    g.addColorStop(0, 'rgba(0,0,0,0)')
    g.addColorStop(1, 'rgba(0,0,0,0.62)')
    ctx.fillStyle = g
    ctx.fillRect(0, 0, w, h)
  } else if (name === 'spotlight') {
    const g = ctx.createRadialGradient(w/2, h/2, Math.min(w, h) * 0.18, w/2, h/2, Math.max(w, h) * 0.62)
    g.addColorStop(0, 'rgba(0,0,0,0)')
    g.addColorStop(1, 'rgba(0,0,0,0.78)')
    ctx.fillStyle = g
    ctx.fillRect(0, 0, w, h)
  } else if (name === 'light-leak') {
    ctx.globalCompositeOperation = 'screen'
    const lx = w * (0.5 + 0.38 * Math.sin(t * 0.9))
    const ly = h * (0.35 + 0.3 * Math.cos(t * 0.7))
    const r = Math.max(w, h) * 0.55
    const g1 = ctx.createRadialGradient(lx, ly, 0, lx, ly, r)
    g1.addColorStop(0, 'rgba(255,150,60,0.55)')
    g1.addColorStop(1, 'rgba(255,150,60,0)')
    ctx.fillStyle = g1
    ctx.fillRect(0, 0, w, h)
    const g2 = ctx.createRadialGradient(w - lx, h - ly, 0, w - lx, h - ly, r * 0.7)
    g2.addColorStop(0, 'rgba(255,60,140,0.35)')
    g2.addColorStop(1, 'rgba(255,60,140,0)')
    ctx.fillStyle = g2
    ctx.fillRect(0, 0, w, h)
  } else if (name === 'particles') {
    ctx.fillStyle = '#ffffff'
    for (let i = 0; i < 70; i++) {
      const speed = 12 + hash01(i * 3 + 1) * 36
      const drift = (hash01(i * 7 + 2) - 0.5) * 30
      const x = (hash01(i * 5 + 3) * w + t * drift + w) % w
      const y = (hash01(i * 11 + 4) * h + t * speed) % h
      const r = 1 + hash01(i * 13 + 5) * 2.6
      ctx.globalAlpha = Math.max(0, Math.min(1, opacity)) * (0.35 + 0.6 * hash01(i * 17 + 6))
      ctx.beginPath()
      ctx.arc(x, y, r, 0, Math.PI * 2)
      ctx.fill()
    }
  }
  ctx.restore()
}

function roundRect(ctx: CanvasRenderingContext2D, x:number,y:number,w:number,h:number,r:number){
  const rr = Math.min(r,w/2,h/2)
  ctx.beginPath()
  ctx.moveTo(x+rr,y)
  ctx.arcTo(x+w,y,x+w,y+h,rr)
  ctx.arcTo(x+w,y+h,x,y+h,rr)
  ctx.arcTo(x,y+h,x,y,rr)
  ctx.arcTo(x,y,x+w,y,rr)
  ctx.closePath()
}
