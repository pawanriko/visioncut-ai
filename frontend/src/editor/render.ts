import type { Clip } from './types'
import { clipTransformAt, filterToCanvas, transitionAlpha } from './renderUtils'

export function drawClipToCanvas(ctx: CanvasRenderingContext2D, clip: Clip, mediaEl: HTMLVideoElement | HTMLImageElement | null, w: number, h: number, localTime?: number) {
  ctx.save()
  const t = localTime ?? 0
  const dur = Math.max(0.0001, (clip.end - clip.start))
  const tr = clipTransformAt(clip, t)
  const ta = transitionAlpha(clip, t, dur)
  ctx.globalAlpha = (tr.opacity ?? 1) * ta
  const cx = w/2 + (tr.x || 0)
  const cy = h/2 + (tr.y || 0)
  ctx.translate(cx, cy)
  ctx.rotate(((tr.rotation || 0) * Math.PI) / 180)
  const scale = tr.scale || 1
  ctx.scale(scale, scale)
  if (clip.type === 'video' || clip.type === 'image') {
    if (mediaEl) {
      const iw = (mediaEl as any).videoWidth || (mediaEl as any).naturalWidth || w
      const ih = (mediaEl as any).videoHeight || (mediaEl as any).naturalHeight || h
      const fit = Math.min(w/iw, h/ih)
      const dw = iw*fit, dh = ih*fit
      ctx.filter = filterToCanvas(clip.filter, clip.filterIntensity ?? 100)
      ctx.drawImage(mediaEl as any, -dw/2, -dh/2, dw, dh)
      ctx.filter = 'none'
    }
  } else if (clip.type === 'text' || clip.type === 'caption' || clip.type === 'sticker') {
    const text = clip.text || ''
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
    ctx.fillStyle = clip.color || '#f5f5f5'
    ctx.fillText(text, 0, 0)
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
