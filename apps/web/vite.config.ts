import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import {loadEnv} from "vite";

export default defineConfig(({mode}) => {
  const env = loadEnv(mode, ".", "");
  const configuredBase = (env.VITE_BASE_URL || "/").trim() || "/";
  const base = configuredBase.endsWith("/") ? configuredBase : `${configuredBase}/`;
  return {
    base,
    plugins: [react()],
    server: {
      port: 5173,
      proxy: { "/api": "http://127.0.0.1:8000" },
    },
    test: {
      environment: "jsdom",
      setupFiles: ["./src/test/setup.ts"],
      clearMocks: true,
    },
  };
});
