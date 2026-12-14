import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import {loadEnv} from "vite";
import {readdirSync, readFileSync} from "node:fs";
import {join} from "node:path";

export default defineConfig(({mode}) => {
  const env = loadEnv(mode, ".", "");
  const configuredBase = (env.VITE_BASE_URL || "/").trim() || "/";
  const base = configuredBase.endsWith("/") ? configuredBase : `${configuredBase}/`;
  return {
    base,
    plugins: [react(), {
      name: "self-host-pdf-assets",
      generateBundle() {
        for (const directory of ["cmaps", "standard_fonts", "wasm"]) {
          const root = join("node_modules/pdfjs-dist", directory);
          for (const name of readdirSync(root)) {
            this.emitFile({type: "asset", fileName: `pdf-assets/${directory}/${name}`, source: readFileSync(join(root, name))});
          }
        }
      },
    }],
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
