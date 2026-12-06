// Writes app/ops/openui/library.json: the OpenUI Lang system prompt and each component's positional argument order,
// generated from src/ops/openui/schema.ts (the single source of truth). Run: npm run openui:export
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

// Node 22.18+ strips TypeScript types itself; the schema module is annotations only.
const here = dirname(fileURLToPath(import.meta.url));
const { specs, ROOT, PROMPT_PREAMBLE } = await import(pathToFileURL(resolve(here, "../src/ops/openui/schema.ts")).href);
const { createLibrary, defineComponent } = await import("@openuidev/lang-core");
const components = Object.entries(specs).map(([name, s]) => defineComponent({ name, description: s.description, props: s.props, component: null }));
const library = createLibrary({ root: ROOT, components });
const prompt = library.prompt({ preamble: PROMPT_PREAMBLE });
const args = Object.fromEntries(Object.entries(specs).map(([name, s]) => [name, Object.keys(s.props.shape)]));
const target = resolve(here, "../../app/ops/openui/library.json");
mkdirSync(dirname(target), { recursive: true });
writeFileSync(target, JSON.stringify({ root: ROOT, args, prompt, generated_by: "frontend/scripts/openui-export.mjs" }, null, 2) + "\n");
console.log(`wrote ${target} (${Object.keys(args).length} components, prompt ${prompt.length} chars)`);
