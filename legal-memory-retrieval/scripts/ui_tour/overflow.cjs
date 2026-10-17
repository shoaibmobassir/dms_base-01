// What is wider than the screen? Lists elements whose right edge passes the viewport (scrolling rows excepted).
// Usage: node scripts/ui_tour/overflow.cjs <who> <desk|phone> <route>
const { chromium, BASE, signIn, settle } = require("./lib.cjs")
const [who = "employee", vp = "phone", route = "/"] = process.argv.slice(2)
;(async () => {
  const b = await chromium.launch()
  const ctx = await signIn(b, who, { viewport: vp === "phone" ? { width: 390, height: 844 } : { width: 1440, height: 900 } })
  const p = await ctx.newPage()
  await p.goto(BASE + "/ui" + route); await settle(p, 2000)
  const wide = await p.evaluate(() => {
    const scrolls = (el) => { for (let e = el.parentElement; e; e = e.parentElement) { const s = getComputedStyle(e); if (/(auto|scroll)/.test(s.overflowX) && e.scrollWidth > e.clientWidth) return true } return false }
    return [...document.querySelectorAll("main *")].filter((el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.right > window.innerWidth + 1 && !scrolls(el) })
      .slice(0, 15).map((el) => ({ tag: el.tagName, cls: String(el.className?.baseVal ?? el.className ?? "").slice(0, 100), right: Math.round(el.getBoundingClientRect().right), text: (el.innerText || "").slice(0, 40) }))
  })
  console.log(wide.length ? JSON.stringify(wide, null, 1) : "nothing overflows")
  await b.close()
})().catch((e) => { console.error(e); process.exit(1) })
