// Browser half of desktop_door_check.py: authorize → IdP → callback → confirmation page → Allow (or the stop page).
const path = require('path');
const fs = require('fs');
const os = require('os');
const pw = require(process.env.PW || path.join(__dirname, '../../frontend/node_modules/playwright'));
(async () => {
  const cache = path.join(os.homedir(), 'Library/Caches/ms-playwright');
  const shell = fs.readdirSync(cache).filter((d) => d.startsWith('chromium_headless_shell')).sort().pop();
  const b = await pw.chromium.launch({ executablePath: process.env.CHROME || path.join(cache, shell, 'chrome-headless-shell-mac-arm64/chrome-headless-shell') });
  const p = await b.newPage({ viewport: { width: 900, height: 760 } });
  const errors = [];
  p.on('pageerror', (e) => errors.push(String(e)));
  await p.goto(process.env.URL, { waitUntil: 'domcontentloaded' });
  const title = await p.textContent('h1').catch(() => '');
  await p.screenshot({ path: `${process.env.OUT}/door_${process.env.STEP}_1.png`, fullPage: true });
  if (process.env.STEP === 'stop') {
    console.log(`stopped: ${title === 'Sign-in stopped'}`);
    console.log(`says: ${(await p.textContent('p')).slice(0, 120)}`);
  } else {
    const body = await p.textContent('body');
    console.log(`confirm page: ${title === 'Allow this sign-in?'}`);
    console.log(`names: ${body.match(/sent to (\S+)/)?.[1] ?? '?'}`);
    await p.click('button[value="allow"]');
    await p.waitForURL(/127\.0\.0\.1:33418\/callback/, { timeout: 15000 });
    await p.screenshot({ path: `${process.env.OUT}/door_${process.env.STEP}_2.png` });
    console.log(`landed: ${new URL(p.url()).host}`);
  }
  console.log(`errors: ${JSON.stringify(errors)}`);
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
