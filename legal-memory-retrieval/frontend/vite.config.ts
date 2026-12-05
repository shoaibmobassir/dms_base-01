import { readdirSync, readFileSync, realpathSync } from "node:fs";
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

// The Word editor (GenOffice's Docs editor, the submodule vendor/genoffice). Its packages ship as TypeScript source and
// are not on npm: each "@genoffice/<name>[/<sub>]" import resolves through that package's own exports map.
const genoffice = path.resolve(rootDir, "vendor/genoffice");
const genofficeAliases = (() => {
  const out: { find: string; replacement: string }[] = [];
  let names: string[] = [];
  try {
    names = readdirSync(path.join(genoffice, "packages"));
  } catch {
    return out; // submodule not checked out: the main app still builds
  }
  for (const dir of names) {
    let pkg: { name?: string; exports?: Record<string, string> };
    try {
      pkg = JSON.parse(readFileSync(path.join(genoffice, "packages", dir, "package.json"), "utf8"));
    } catch {
      continue;
    }
    for (const [sub, file] of Object.entries(pkg.exports ?? {})) {
      if (typeof file !== "string") continue;
      out.push({ find: sub === "." ? pkg.name! : `${pkg.name}/${sub.slice(2)}`, replacement: path.join(genoffice, "packages", dir, file) });
    }
  }
  // Longest first, so "@genoffice/docx-engine/zip-splice" wins over "@genoffice/docx-engine".
  return out.sort((a, b) => b.find.length - a.find.length);
})();

export default defineConfig({
  base: "/ui/",
  plugins: [react()],
  resolve: {
    alias: [
      { find: "@", replacement: path.resolve(rootDir, "./src") },
      { find: "@openuidev/devtools", replacement: path.resolve(rootDir, "./src/ops/openui/no-devtools.ts") },
      ...genofficeAliases.map(({ find, replacement }) => ({ find: new RegExp(`^${find.replace(/[/.]/g, "\\$&")}$`), replacement })),
      // Assets its stylesheets name by package path (url('@genoffice/ui/fonts/Carlito-Regular.ttf')), outside the exports.
      { find: /^@genoffice\/([a-z0-9-]+)\/(.+\.(?:ttf|otf|woff2?|png|svg|json))$/, replacement: `${genoffice}/packages/$1/src/$2` },
    ],
  },
  build: {
    outDir: "../static",
    emptyOutDir: false,
    rollupOptions: {
      // The web app, the Word pane (plan 38, phase 6) served at /ui/addin/word.html, and the Word editor at
      // /ui/editor/word.html (opened inside the app for one document).
      input: {
        main: path.resolve(rootDir, "index.html"),
        word: path.resolve(rootDir, "addin/word.html"),
        editor: path.resolve(rootDir, "editor/word.html"),
      },
    },
  },
  server: {
    // Bind IPv4 so http://127.0.0.1:5173 works (default is often [::1] only).
    host: "127.0.0.1",
    port: Number(process.env.VITE_PORT ?? 5173),
    fs: { allow: [searchForWorkspaceRoot(rootDir), modulesDir, genoffice] },
    proxy: {
      // VITE_API_PROXY points a second checkout's dev server at its own API (e.g. a worktree on :8021).
      "/api": process.env.VITE_API_PROXY ?? "http://127.0.0.1:8000",
    },
  },
});
