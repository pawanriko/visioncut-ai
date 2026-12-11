// Synthesized sound effects + beat loop, generated locally with WebAudio.
// No audio assets are downloaded — each effect is rendered offline to a WAV
// blob that then flows through the normal upload -> asset -> timeline path.

export type SfxName = 'whoosh' | 'pop' | 'ding' | 'riser' | 'click' | 'success' | 'beat-loop' | 'lofi-loop' | 'upbeat-loop'

export const SFX_LIST: { id: SfxName; label: string }[] = [
  { id: 'whoosh', label: 'Whoosh' },
  { id: 'pop', label: 'Pop' },
  { id: 'ding', label: 'Ding' },
  { id: 'riser', label: 'Riser' },
  { id: 'click', label: 'Click' },
  { id: 'success', label: 'Success' },
  { id: 'beat-loop', label: 'Beat loop' },
  { id: 'lofi-loop', label: 'Lofi loop' },
  { id: 'upbeat-loop', label: 'Upbeat loop' },
]

function noiseBuffer(ctx: OfflineAudioContext, seconds: number): AudioBuffer {
  const len = Math.floor(ctx.sampleRate * seconds)
  const buf = ctx.createBuffer(1, len, ctx.sampleRate)
  const data = buf.getChannelData(0)
  for (let i = 0; i < len; i++) data[i] = Math.random() * 2 - 1
  return buf
}

function adsrGain(ctx: OfflineAudioContext, at: number, peak: number, attack: number, decayEnd: number) {
  const g = ctx.createGain()
  g.gain.setValueAtTime(0.0001, at)
  g.gain.exponentialRampToValueAtTime(Math.max(peak, 0.0002), at + attack)
  g.gain.exponentialRampToValueAtTime(0.0001, at + decayEnd)
  return g
}

export async function synthSfx(name: SfxName): Promise<Blob> {
  const sr = 22050
  const durations: Record<SfxName, number> = {
    whoosh: 0.8, pop: 0.3, ding: 1.4, riser: 2.0, click: 0.15, success: 1.1, 'beat-loop': 9.6, 'lofi-loop': 13.4, 'upbeat-loop': 8.6,
  }
  const dur = durations[name]
  const ctx = new OfflineAudioContext(2, Math.floor(sr * dur), sr)
  const out = ctx.createGain()
  out.gain.value = 0.9
  out.connect(ctx.destination)

  if (name === 'whoosh') {
    const src = ctx.createBufferSource(); src.buffer = noiseBuffer(ctx, dur)
    const bp = ctx.createBiquadFilter(); bp.type = 'bandpass'; bp.Q.value = 1.1
    bp.frequency.setValueAtTime(320, 0)
    bp.frequency.exponentialRampToValueAtTime(3400, 0.35)
    bp.frequency.exponentialRampToValueAtTime(420, 0.8)
    const g = adsrGain(ctx, 0, 0.85, 0.18, 0.8)
    src.connect(bp).connect(g).connect(out); src.start(0)
  } else if (name === 'pop') {
    const osc = ctx.createOscillator(); osc.type = 'sine'
    osc.frequency.setValueAtTime(520, 0)
    osc.frequency.exponentialRampToValueAtTime(70, 0.12)
    const g = adsrGain(ctx, 0, 0.9, 0.008, 0.22)
    osc.connect(g).connect(out); osc.start(0); osc.stop(0.3)
    const nz = ctx.createBufferSource(); nz.buffer = noiseBuffer(ctx, 0.05)
    const hp = ctx.createBiquadFilter(); hp.type = 'highpass'; hp.frequency.value = 2500
    const ng = adsrGain(ctx, 0, 0.4, 0.004, 0.05)
    nz.connect(hp).connect(ng).connect(out); nz.start(0)
  } else if (name === 'ding') {
    [[1567.98, 0.5, 1.3], [2093.0, 0.18, 0.8], [2637.0, 0.08, 0.5]].forEach(([f, p, d]) => {
      const osc = ctx.createOscillator(); osc.type = 'sine'; osc.frequency.value = f
      const g = adsrGain(ctx, 0, p, 0.005, d)
      osc.connect(g).connect(out); osc.start(0); osc.stop(d + 0.05)
    })
  } else if (name === 'riser') {
    const osc = ctx.createOscillator(); osc.type = 'sawtooth'
    osc.frequency.setValueAtTime(110, 0)
    osc.frequency.exponentialRampToValueAtTime(990, 1.9)
    const lp = ctx.createBiquadFilter(); lp.type = 'lowpass'; lp.frequency.value = 3200
    const g = ctx.createGain()
    g.gain.setValueAtTime(0.0001, 0)
    g.gain.exponentialRampToValueAtTime(0.4, 1.85)
    g.gain.exponentialRampToValueAtTime(0.0001, 2.0)
    osc.connect(lp).connect(g).connect(out); osc.start(0); osc.stop(2.0)
    const nz = ctx.createBufferSource(); nz.buffer = noiseBuffer(ctx, 2.0)
    const bp = ctx.createBiquadFilter(); bp.type = 'bandpass'; bp.Q.value = 2
    bp.frequency.setValueAtTime(500, 0)
    bp.frequency.exponentialRampToValueAtTime(6000, 1.9)
    const ng = adsrGain(ctx, 0, 0.16, 1.6, 2.0)
    nz.connect(bp).connect(ng).connect(out); nz.start(0)
  } else if (name === 'click') {
    const osc = ctx.createOscillator(); osc.type = 'square'; osc.frequency.value = 1800
    const g = adsrGain(ctx, 0, 0.35, 0.003, 0.06)
    osc.connect(g).connect(out); osc.start(0); osc.stop(0.12)
    const nz = ctx.createBufferSource(); nz.buffer = noiseBuffer(ctx, 0.04)
    const hp = ctx.createBiquadFilter(); hp.type = 'highpass'; hp.frequency.value = 3000
    const ng = adsrGain(ctx, 0, 0.5, 0.002, 0.04)
    nz.connect(hp).connect(ng).connect(out); nz.start(0)
  } else if (name === 'success') {
    [523.25, 659.25, 783.99, 1046.5].forEach((f, i) => {
      const at = i * 0.13
      const osc = ctx.createOscillator(); osc.type = 'triangle'; osc.frequency.value = f
      const g = adsrGain(ctx, at, 0.45, 0.01, 0.55)
      osc.connect(g).connect(out); osc.start(at); osc.stop(at + 0.65)
    })
  } else if (name === 'beat-loop' || name === 'lofi-loop' || name === 'upbeat-loop') {
    const cfg = name === 'lofi-loop'
      ? { bpm: 72, kick: 0.55, hat: 0.14, bass: 0.3, roots: [110, 87.31, 98, 82.41] }
      : name === 'upbeat-loop'
        ? { bpm: 112, kick: 1.0, hat: 0.32, bass: 0.5, roots: [110, 110, 130.81, 98] }
        : { bpm: 100, kick: 0.95, hat: 0.3, bass: 0.4, roots: [55, 55, 65.41, 49] }
    const bpm = cfg.bpm, beat = 60 / bpm, bars = 4
    const kick = (at: number) => {
      const osc = ctx.createOscillator(); osc.type = 'sine'
      osc.frequency.setValueAtTime(150, at)
      osc.frequency.exponentialRampToValueAtTime(45, at + 0.16)
      const g = adsrGain(ctx, at, cfg.kick, 0.004, 0.28)
      osc.connect(g).connect(out); osc.start(at); osc.stop(at + 0.35)
    }
    const hat = (at: number, open = false) => {
      const nz = ctx.createBufferSource(); nz.buffer = noiseBuffer(ctx, open ? 0.22 : 0.06)
      const hp = ctx.createBiquadFilter(); hp.type = 'highpass'; hp.frequency.value = 6500
      const g = adsrGain(ctx, at, open ? cfg.hat * 0.75 : cfg.hat, 0.002, open ? 0.2 : 0.05)
      nz.connect(hp).connect(g).connect(out); nz.start(at)
    }
    const bass = (at: number, freq: number) => {
      const osc = ctx.createOscillator(); osc.type = 'triangle'; osc.frequency.value = freq
      const g = adsrGain(ctx, at, cfg.bass, 0.01, beat * 0.9)
      osc.connect(g).connect(out); osc.start(at); osc.stop(at + beat)
    }
    const roots = cfg.roots
    for (let bar = 0; bar < bars; bar++) {
      const t0 = bar * beat * 4
      for (let b = 0; b < 4; b++) {
        kick(t0 + b * beat)
        hat(t0 + b * beat + beat / 2, b === 3)
        hat(t0 + b * beat, false)
      }
      bass(t0, roots[bar])
      bass(t0 + beat * 1.5, roots[bar])
      bass(t0 + beat * 3, roots[bar] * 1.5)
    }
  }

  const rendered = await ctx.startRendering()
  return bufferToWav(rendered)
}

export function bufferToWav(buffer: AudioBuffer): Blob {
  const numChannels = buffer.numberOfChannels
  const sr = buffer.sampleRate
  const len = buffer.length
  const bytesPerSample = 2
  const blockAlign = numChannels * bytesPerSample
  const dataSize = len * blockAlign
  const out = new ArrayBuffer(44 + dataSize)
  const view = new DataView(out)
  const writeStr = (off: number, s: string) => { for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i)) }
  writeStr(0, 'RIFF'); view.setUint32(4, 36 + dataSize, true); writeStr(8, 'WAVE')
  writeStr(12, 'fmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true)
  view.setUint16(22, numChannels, true); view.setUint32(24, sr, true)
  view.setUint32(28, sr * blockAlign, true); view.setUint16(32, blockAlign, true); view.setUint16(34, 16, true)
  writeStr(36, 'data'); view.setUint32(40, dataSize, true)
  const channels: Float32Array[] = []
  for (let c = 0; c < numChannels; c++) channels.push(buffer.getChannelData(c))
  let off = 44
  for (let i = 0; i < len; i++) {
    for (let c = 0; c < numChannels; c++) {
      const v = Math.max(-1, Math.min(1, channels[c][i]))
      view.setInt16(off, v < 0 ? v * 0x8000 : v * 0x7fff, true); off += 2
    }
  }
  return new Blob([out], { type: 'audio/wav' })
}
