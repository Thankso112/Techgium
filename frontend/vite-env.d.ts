/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** "false" disables MSW + the mock socket and talks to a real backend. */
  readonly VITE_USE_MOCKS?: string;
  /** REST base path. Defaults to /api. */
  readonly VITE_API_BASE?: string;
  /** WebSocket base URL. Defaults to same-origin /ws. */
  readonly VITE_WS_BASE?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
