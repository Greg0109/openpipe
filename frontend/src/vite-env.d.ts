/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** "1" switches the api client to in-memory fixtures (dev only). */
  readonly VITE_MOCK_API?: string;
}
