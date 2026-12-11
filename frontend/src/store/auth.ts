import { create } from 'zustand'
import { api, resetCsrf } from '../api/client'

export type User = {
  id: number
  username: string
  email: string
  defaults: {
    transcription_provider: string
    transcription_model: string
    scoring_provider: string
    scoring_model: string
  }
}

type AuthState = {
  user: User | null
  loading: boolean
  fetchSession: () => Promise<void>
  login: (username: string, password: string) => Promise<void>
  signup: (username: string, email: string, password: string) => Promise<void>
  logout: () => Promise<void>
}

export const useAuthStore = create<AuthState>((set) => ({
  user: null,
  loading: true,
  fetchSession: async () => {
    try {
      const data = await api<{ authenticated: boolean; user: User | null }>('/api/accounts/session/')
      set({ user: data.user, loading: false })
    } catch {
      set({ user: null, loading: false })
    }
  },
  login: async (username, password) => {
    const data = await api<{ user: User }>('/api/accounts/login/', { method: 'POST', body: JSON.stringify({ username, password }) })
    set({ user: data.user })
  },
  signup: async (username, email, password) => {
    const data = await api<{ user: User }>('/api/accounts/signup/', { method: 'POST', body: JSON.stringify({ username, email, password }) })
    set({ user: data.user })
  },
  logout: async () => {
    await api('/api/accounts/logout/', { method: 'POST' })
    resetCsrf()
    set({ user: null })
  },
}))
