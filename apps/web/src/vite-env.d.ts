/// <reference types="vite/client" />

declare module "*.css";

interface ImportMetaEnv {
  readonly VITE_APP_VERSION?: string;
  readonly VITE_RELEASED_AT?: string;
}
