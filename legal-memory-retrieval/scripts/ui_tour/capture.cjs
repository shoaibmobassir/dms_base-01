// Capture screens as one test person: a full-viewport screenshot and a JSON outline (headings, buttons, failed API calls,
// console errors, horizontal overflow, small targets) per route.
// Usage: node scripts/ui_tour/capture.cjs <manager|employee|readonly> <desk|phone> <name>=<route> [<name>=<route> …]
//   e.g. node scripts/ui_tour/capture.cjs employee phone library=/library matter=/matters/MTR-2018-00166
// Output: $TOUR_OUT (default var/ui-tour)/<who>-<vp>-<name>.png and <who>-<vp>.json
const fs = require("fs")
const path = require("path")
const { chromium, BASE, OUT, signIn, watch, settle, outline } = require("./lib.cjs")
const [who, vp, ...pairs] = process.argv.slice(2)
if (!who || !vp || !pairs.length) { console.error("usage: capture.cjs <who> <desk|phone> name=/route …"); process.exit(2) }
const size = vp === "phone" ? { width: 390, height: 844 } : vp === "tablet" ? { width: 820, height: 1180 } : { width: 1440, height: 900 }
;(async () => {
  const browser = await chromium.launch()
  const ctx = await signIn(browser, who, { viewport: size })
  if (process.env.THEME === "dark") await ctx.addInitScript(() => localStorage.setItem("precentis.theme", "dark"))
  const page = await ctx.newPage()
  const log = []; watch(page, log)
  const notes = []
  for (const pair of pairs) {
    const at = pair.indexOf("=")
    const name = pair.slice(0, at), route = pair.slice(at + 1)
    const t0 = Date.now()
    await page.goto(BASE + "/ui" + route, { waitUntil: "domcontentloaded" })
    await settle(page, 1500)
    const file = path.join(OUT, `${who}-${vp}-${name}.png`)
    await page.screenshot({ path: file })
    notes.push({ name, route, ms: Date.now() - t0, file, ...(await outline(page)), log: log.splice(0).filter((l) => !l.includes("Loading the font")) })
    process.stdout.write(`${name} `)
  }
  fs.writeFileSync(path.join(OUT, `${who}-${vp}.json`), JSON.stringify(notes, null, 1))
  await browser.close()
  console.log(`\n${notes.length} screens → ${OUT}`)
})().catch((e) => { console.error(e); process.exit(1) })
