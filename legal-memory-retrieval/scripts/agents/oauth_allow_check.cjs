// Browser half of oauth_allow_check.py: Settings → AI agents acting for you → Allow / Stop a sign-in client.
const path = require('path');
const pw = require(process.env.PW || path.join(__dirname, '../../frontend/node_modules/playwright'));
const fs = require('fs');
const os = require('os');
(async () => {
  const cache = path.join(os.homedir(), 'Library/Caches/ms-playwright');
  const shell = fs.readdirSync(cache).filter((d) => d.startsWith('chromium_headless_shell')).sort().pop();
  const exe = process.env.CHROME || path.join(cache, shell, 'chrome-headless-shell-mac-arm64/chrome-headless-shell');
  const b = await pw.chromium.launch({ executablePath: exe });
  const ctx = await b.newContext({ viewport: { width: 1280, height: 900 } });
  const url = new URL(process.env.BASE);
  const cookies = JSON.parse(process.env.COOKIES);
  await ctx.addCookies(Object.entries(cookies).map(([name, value]) => ({ name, value, domain: url.hostname, path: '/', httpOnly: name.endsWith('session'), sameSite: 'Lax' })));
  const p = await ctx.newPage();
  const errors = [];
  p.on('pageerror', (e) => errors.push(String(e)));
  p.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  await p.goto(`${process.env.BASE}/ui/settings`, { waitUntil: 'domcontentloaded' });
  const btn = p.locator(`[data-testid="oauth-grant-${process.env.CLIENT}"]`);
  await btn.waitFor({ timeout: 20000 });
  await btn.scrollIntoViewIfNeeded();
  const want = process.env.STEP === 'allow' ? 'Allow' : 'Stop';
  await btn.click();
  await p.locator('[role="alertdialog"] button, [role="dialog"] button').filter({ hasText: new RegExp(`^${want}$`) }).last().click();
  await p.waitForFunction(([cid, w]) => {
    const el = document.querySelector(`[data-testid="oauth-grant-${cid}"]`);
    return el && el.textContent && !el.textContent.startsWith(w);
  }, [process.env.CLIENT, want], { timeout: 15000 });
  const line = await btn.locator('xpath=..').textContent();
  await p.screenshot({ path: `${process.env.OUT}/f2_${process.env.STEP}.png`, fullPage: true });
  console.log(`line: ${line}`);
  console.log(`allowed: ${/: allowed/.test(line)}`);
  console.log(`errors: ${JSON.stringify(errors.slice(0, 3))}`);
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
