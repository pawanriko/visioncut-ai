/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Absolute backend origin for wrapped (mobile/desktop) builds, e.g. https://visioncut.example.com. Empty = same-origin (web). */
  readonly VITE_API_BASE_URL?: string
  /** Set to "1" in mobile/desktop shell builds so routing works from local files. */
  readonly VITE_APP_SHELL?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
