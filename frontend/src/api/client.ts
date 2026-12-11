export type ApiError = { error?: string; code?: string; [k: string]: any }

let csrfToken: string | null = null

async function ensureCsrf(): Promise<string> {
  if (csrfToken) return csrfToken
  const res = await fetch('/api/accounts/csrf/', { credentials: 'include' })
  const data = await res.json()
  csrfToken = data.csrfToken
  return csrfToken!
}

export async function api<T>(path: string, opts: RequestInit = {}): Promise<T> {
  const method = (opts.method || 'GET').toUpperCase()
  const headers: Record<string, string> = { ...(opts.headers as any || {}) }
  if (!headers['Content-Type'] && opts.body && !(opts.body instanceof FormData)) {
    headers['Content-Type'] = 'application/json'
  }
  if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) {
    headers['X-CSRFToken'] = await ensureCsrf()
  }
  const res = await fetch(path, { ...opts, method, headers, credentials: 'include' })
  const text = await res.text()
  let data: any = null
  try { data = text ? JSON.parse(text) : null } catch { data = { error: text || res.statusText } }
  if (!res.ok) {
    const err: any = new Error((data && (data.error || data.message)) || `Request failed (${res.status})`)
    err.status = res.status
    err.data = data
    throw err
  }
  return data as T
}

export function resetCsrf() { csrfToken = null }
