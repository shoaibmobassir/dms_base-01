// Parse OpenUI Lang programs (files given as arguments, or SSE captures) against the MatterOps library and report
// errors: the contract check between the Python serializer / the model and the React renderer. npm run openui:check -- f1 f2
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
const here = dirname(fileURLToPath(import.meta.url));
const { specs, ROOT } = await import(pathToFileURL(resolve(here, "../src/ops/openui/schema.ts")).href);
const { createLibrary, createParser, defineComponent } = await import("@openuidev/lang-core");
const lib = createLibrary({ root: ROOT, components: Object.entries(specs).map(([name, s]) => defineComponent({ name, description: s.description, props: s.props, component: null })) });
const parser = createParser(lib.toJSONSchema());
let bad = 0;
for (const f of process.argv.slice(2)) {
  let text = readFileSync(f, "utf8");
  if (text.includes("event: ")) {   // an SSE capture: rebuild the program from delta events
    let prog = "";
    for (const block of text.split("\n\n")) {
      const ev = block.split("\n").find((l) => l.startsWith("event: "))?.slice(7);
      const data = block.split("\n").find((l) => l.startsWith("data: "))?.slice(6);
      if (ev === "reset") prog = "";
      if (ev === "delta" && data) prog += JSON.parse(data).text;
    }
    text = prog;
  }
  const r = parser.parse(text);
  const errs = r.meta.errors ?? [];
  if (!r.root || errs.length || r.meta.unresolved.length) bad++;
  console.log(`${f.split("/").pop()}: root=${r.root?.typeName ?? "none"} statements=${r.meta.statementCount} errors=${errs.length} unresolved=${r.meta.unresolved.length} orphaned=${r.meta.orphaned.length}`);
  for (const e of errs.slice(0, 5)) console.log("   ", e.code, e.message);
}
process.exit(bad ? 1 : 0);
