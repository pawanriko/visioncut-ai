export function formatTimecode(seconds: number): string {
  const s = Math.max(0, seconds || 0)
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = Math.floor(s % 60)
  const ms = Math.floor((s % 1) * 10)
  if (h > 0) return `${h}:${String(m).padStart(2,'0')}:${String(sec).padStart(2,'0')}.${ms}`
  return `${m}:${String(sec).padStart(2,'0')}.${ms}`
}

export function clamp(n:number, min:number, max:number){ return Math.max(min, Math.min(max, n)) }
