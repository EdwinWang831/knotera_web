// node tools/spine-check.cjs — the margin hairline: the notch must glide (no page-sized steps) when scrolling, clicking and dragging.
const fs = require('fs'), path = require('path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {cachedFont} = require('./fonts.cjs');
const DIR = path.join(__dirname, '..', '..'), OUTROOT = process.env.ARTIFACT_DIR || path.join(require('os').tmpdir(), 'knotera-check');
const TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.mjs': 'text/javascript', '.png': 'image/png', '.woff2': 'font/woff2'};
(async () => {
  const b = await chromium.launch({...(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {})});
  const ctx = await b.newContext({viewport: {width: 1440, height: 900}, colorScheme: 'light'});
  await ctx.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, async r => { const u = r.request().url(); try { return r.fulfill({path: cachedFont(u), contentType: u.includes('googleapis') ? 'text/css' : 'font/woff2', headers: {'access-control-allow-origin': '*'}}); } catch { return r.abort(); } });
  await ctx.route('http://duo.test/**', r => { const p = decodeURIComponent(new URL(r.request().url()).pathname).slice(1) || 'knotera.html', f = path.join(DIR, p);
    return fs.existsSync(f) ? r.fulfill({path: f, contentType: TYPES[path.extname(f)] || 'application/octet-stream'}) : r.fulfill({status: 404}); });
  const pg = await ctx.newPage(); let errors = 0;
  pg.on('pageerror', e => { errors++; console.log('pageerror', e.message); });
  await pg.goto('http://duo.test/knotera.html'); await pg.waitForTimeout(2600);
  const H = await pg.evaluate(() => { const r = document.getElementById('hair').getBoundingClientRect(); return {x: r.left + .5, top: r.top, h: r.height}; });
  // log the notch's y every frame
  await pg.evaluate(() => { window.__log = []; const n = document.querySelector('.notch'); const f = () => { window.__log.push(n.getBoundingClientRect().top); requestAnimationFrame(f); }; requestAnimationFrame(f); });
  const take = async () => { const l = await pg.evaluate(() => { const l = window.__log; window.__log = []; return l; }); let max = 0; for (let i = 1; i < l.length; i++) max = Math.max(max, Math.abs(l[i] - l[i - 1])); return {frames: l.length, from: l[0]?.toFixed(1), to: l.at(-1)?.toFixed(1), maxStep: max.toFixed(2)}; };
  const page = () => pg.evaluate(() => document.getElementById('scrub').getAttribute('aria-valuenow'));
  const slot = H.h / 31;
  console.log('one page on the hairline =', slot.toFixed(1), 'px');
  await take();
  await pg.mouse.move(500, 500); for (let i = 0; i < 12; i++) { await pg.mouse.wheel(0, 90); await pg.waitForTimeout(60); } await pg.waitForTimeout(700);
  console.log('wheel  ', JSON.stringify(await take()), 'page', await page());
  await pg.mouse.move(H.x + 6, H.top + slot * 4.5); await pg.waitForTimeout(100); await pg.mouse.down(); await pg.mouse.up(); await pg.waitForTimeout(1400);
  console.log('click 5', JSON.stringify(await take()), 'page', await page());
  await pg.mouse.move(H.x + 6, H.top + slot * 4.6); await pg.mouse.down();
  for (let i = 1; i <= 40; i++) { await pg.mouse.move(H.x + 6, H.top + slot * (4.6 + i * 0.1)); await pg.waitForTimeout(16); }
  await pg.waitForTimeout(400);
  const notchY = await pg.evaluate(() => document.querySelector('.notch').getBoundingClientRect().top + 1);
  console.log('drag   ', JSON.stringify(await take()), 'page', await page(), '| pointer', (H.top + slot * 8.6).toFixed(1), 'notch', notchY.toFixed(1));
  await pg.mouse.up(); await pg.waitForTimeout(300);
  console.log('after up page', await page(), 'scrubbing', await pg.evaluate(() => document.getElementById('spine').className), 'errors', errors);
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
