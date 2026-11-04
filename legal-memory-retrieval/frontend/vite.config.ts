import { realpathSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig, searchForWorkspaceRoot } from "vite";
import react from "@vitejs/plugin-react";

const rootDir = path.dirname(fileURLToPath(import.meta.url));
// A worktree often links node_modules to another checkout's. Vite only serves files under the project, so the icon
// font (and any other asset in node_modules) came back "403 Restricted" and icons showed as their names.
const modulesDir = (() => {
  try {
    return realpathSync(path.resolve(rootDir, "node_modules"));
  } catch {
    return path.resolve(rootDir, "node_modules");
  }
})();

export default defineConfig({
  base: "/ui/",
  plugins: [react()],
  resolve: {
    alias: {
      "@": path.resolve(rootDir, "./src"),
    },
  },
  build: {
    outDir: "../static",
    emptyOutDir: false,
    rollupOptions: {
      // The web app, and the Word pane (plan 38, phase 6) served at /ui/addin/word.html.
      input: { main: path.resolve(rootDir, "index.html"), word: path.resolve(rootDir, "addin/word.html") },
    },
  },
  server: {
    // Bind IPv4 so http://127.0.0.1:5173 works (default is often [::1] only).
    host: "127.0.0.1",
    port: Number(process.env.VITE_PORT ?? 5173),
    fs: { allow: [searchForWorkspaceRoot(rootDir), modulesDir] },
    proxy: {
      // VITE_API_PROXY points a second checkout's dev server at its own API (e.g. a worktree on :8021).
      "/api": process.env.VITE_API_PROXY ?? "http://127.0.0.1:8000",
    },
  },
});
