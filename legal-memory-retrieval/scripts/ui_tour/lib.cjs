// UI tour helpers (plan 27): sign in as a test person through the real sign-in page and capture evidence.
// Usage from a tour script: const { chromium, BASE, OUT, signIn, watch, settle, outline } = require("./lib.cjs")
// BASE defaults to the audit server http://127.0.0.1:8040 (see docs/plan/27a_ui_agent_playbook.md §2).
const fs = require("fs")
const path = require("path")
const crypto = require("crypto")
// Paths are relative to this checkout: scripts/ui_tour/ → legal-memory-retrieval/.
const ROOT = path.resolve(__dirname, "..", "..")
const FE = path.join(ROOT, "frontend")
const pw = require(path.join(FE, "node_modules/playwright"))
const chromium = { launch: (o = {}) => pw.chromium.launch({ channel: "chrome", ...o }) }
// Made by scripts/create_test_accounts.py (git-ignored): the three plan-26 test people and their authenticator secrets.
const ACCOUNTS = process.env.TEST_ACCOUNTS || path.join(ROOT, "var", "test-accounts.txt")
const BASE = process.env.BASE || "http://127.0.0.1:8040"
// Screenshots and page notes go under var/ (git-ignored); TOUR_OUT puts one run in its own folder.
const OUT = process.env.TOUR_OUT || path.join(ROOT, "var", "ui-tour")
fs.mkdirSync(OUT, { recursive: true })

function accounts() {
  const txt = fs.existsSync(ACCOUNTS) ? fs.readFileSync(ACCOUNTS, "utf8") : ""
  // The plan-26 test people, when this database has them (the lab firm does not).
  const password = txt.match(/^Password \(all three\): (.+)$/m)?.[1].trim()
  const people = {}
  for (const [key, label] of [["manager", "Test Manager"], ["employee", "Test Employee"], ["readonly", "Test Read-only"]]) {
    const block = txt.split(label)[1]
    if (!block) continue
    people[key] = {
      email: block.match(/<([^>]+)>/)[1],
      secret: block.match(/authenticator secret: (\S+)/)[1],
    }
  }
  // The dummy firm's people (plan 28), by first name: helena, arjun, clara, sofia…
  const extra = process.env.DUMMY_ACCOUNTS
  if (extra && fs.existsSync(extra)) {
    const t = fs.readFileSync(extra, "utf8")
    const pw = t.match(/^Password \(all\): (.+)$/m)?.[1].trim()
    for (const m of t.matchAll(/^(\S+?)\.\S* <([^>]+)> MEM-\d+\n\s+secret: (\S+)/gm)) {
      people[m[1].normalize("NFD").replace(/[^a-z]/g, "")] = { email: m[2], secret: m[3], password: pw }
    }
  }
  return { password, people }
}

function base32(s) {
  const a = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
  let bits = ""
  for (const c of s.replace(/=+$/, "").toUpperCase()) bits += a.indexOf(c).toString(2).padStart(5, "0")
  const out = []
  for (let i = 0; i + 8 <= bits.length; i += 8) out.push(parseInt(bits.slice(i, i + 8), 2))
  return Buffer.from(out)
}

function totp(secret, offset = 0) {
  const counter = Math.floor(Date.now() / 1000 / 30) + offset
  const buf = Buffer.alloc(8)
  buf.writeBigUInt64BE(BigInt(counter))
  const h = crypto.createHmac("sha1", base32(secret)).update(buf).digest()
  const o = h[h.length - 1] & 0xf
  const code = ((h.readUInt32BE(o) & 0x7fffffff) % 1e6).toString().padStart(6, "0")
  return code
}

// Signed-in sessions are shared by every run (and every agent), so one person signs in once per few hours:
// an authenticator code works once, and two runs signing in at the same moment would refuse each other.
const STATE = path.join(ROOT, "var", "ui-tour-state", new URL(BASE).port || "80")
fs.mkdirSync(STATE, { recursive: true })

async function signIn(browser, who, { viewport = { width: 1440, height: 900 } } = {}) {
  // Phones and tablets are touch screens: emulate that, so pointer: coarse rules and touch layouts are what we see.
  const touch = viewport.width < 1024 ? { hasTouch: true, isMobile: true } : {}
  const stateFile = path.join(STATE, `state-${who}.json`)
  if (fs.existsSync(stateFile) && Date.now() - fs.statSync(stateFile).mtimeMs < 6 * 3600e3) {
    const ctx = await browser.newContext({ viewport, ...touch, storageState: stateFile })
    // Ask the server from a page on its own origin (a blank page cannot send the session cookie).
    const probe = await ctx.newPage()
    const ok = await probe.request.get(BASE + "/api/auth/session").then((r) => r.ok()).catch(() => false)
    await probe.close()
    if (ok) return ctx
    await ctx.close()
  }
  const { password, people } = accounts()
  const p = people[who]
  for (let attempt = 0; attempt < 3; attempt++) {
    const ctx = await browser.newContext({ viewport, ...touch })
    const page = await ctx.newPage()
    await page.goto(BASE + "/ui/login")
    await page.getByLabel("Work email").first().fill(p.email)
    await page.locator('[data-testid="sign-in-email"] button[type=submit]').click()
    await page.getByLabel("Password").fill(p.password || password)
    await page.locator('[data-testid="sign-in-password"] button[type=submit]').click()
    await page.getByLabel("Authenticator code").fill(totp(p.secret))
    await page.getByLabel("Authenticator code").press("Enter")
    try {
      await page.waitForSelector('[data-testid="sign-in"]', { state: "detached", timeout: 15000 })
      await ctx.storageState({ path: stateFile })
      await page.close()
      return ctx
    } catch {
      // The code was used already (another run signed in this half-minute): wait for the next one.
      await ctx.close()
      await new Promise((r) => setTimeout(r, (31 - (Math.floor(Date.now() / 1000) % 30)) * 1000))
    }
  }
  throw new Error(`could not sign in as ${who}`)
}

// Collect console errors and failing API responses for a page.
function watch(page, log) {
  page.on("console", (m) => { if (m.type() === "error" || m.type() === "warning") log.push(`[console.${m.type()}] ${m.text().slice(0, 300)}`) })
  page.on("pageerror", (e) => log.push(`[pageerror] ${String(e).slice(0, 300)}`))
  page.on("response", (r) => { if (r.status() >= 400 && r.url().includes("/api/")) log.push(`[http ${r.status()}] ${r.request().method()} ${r.url().replace(BASE, "")}`) })
}

async function settle(page, ms = 1200) {
  try { await page.waitForLoadState("networkidle", { timeout: 8000 }) } catch {}
  await page.waitForTimeout(ms)
}

// A compact text outline of what is on screen: headings, buttons, links, inputs, and body text length.
async function outline(page) {
  return page.evaluate(() => {
    const vis = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el); return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none" }
    const t = (el) => (el.getAttribute("aria-label") || el.innerText || el.getAttribute("placeholder") || el.getAttribute("title") || "").replace(/\s+/g, " ").trim().slice(0, 80)
    const pick = (sel) => [...document.querySelectorAll(sel)].filter(vis).map(t).filter(Boolean)
    const main = document.querySelector("main") || document.body
    return {
      title: document.title,
      url: location.pathname + location.search + location.hash,
      h: pick("h1,h2,h3"),
      buttons: pick("button,[role=button]"),
      links: pick("main a"),
      inputs: pick("input,textarea,select"),
      tabs: pick("[role=tab]"),
      text: main.innerText.replace(/\n{2,}/g, "\n").slice(0, 2500),
      overflowX: document.documentElement.scrollWidth > window.innerWidth + 1,
      smallTargets: [...document.querySelectorAll("button,a,[role=button],input")].filter(vis).filter((el) => { const r = el.getBoundingClientRect(); return r.height < 24 || r.width < 24 }).length,
    }
  })
}

module.exports = { chromium, BASE, OUT, signIn, watch, settle, outline, accounts, totp }
