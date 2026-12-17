const fs = require('fs'), path = require('path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {cachedFont} = require('./fonts.cjs');
const DIR = path.join(__dirname, '..', '..'), OUTROOT = process.env.ARTIFACT_DIR || path.join(require('os').tmpdir(), 'knotera-check');
const TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.mjs': 'text/javascript', '.png': 'image/png'};
(async () => {
  const b = await chromium.launch({...(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {})});
  const ctx = await b.newContext({viewport: {width: 390, height: 780}, deviceScaleFactor: 2, isMobile: true, hasTouch: true});
  await ctx.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, async r => { const u = r.request().url(); try { return r.fulfill({path: cachedFont(u), contentType: u.includes('googleapis') ? 'text/css' : 'font/woff2', headers: {'access-control-allow-origin': '*'}}); } catch { return r.abort(); } });
  await ctx.route('http://duo.test/**', r => { const p = decodeURIComponent(new URL(r.request().url()).pathname).slice(1) || 'knotera.html', f = path.join(DIR, p);
    return fs.existsSync(f) ? r.fulfill({path: f, contentType: TYPES[path.extname(f)] || 'application/octet-stream'}) : r.fulfill({status: 404}); });
  const pg = await ctx.newPage(); let errors = 0; pg.on('pageerror', e => { errors++; console.log('pageerror', e.message); });
  await pg.goto('http://duo.test/knotera.html#home'); await pg.waitForTimeout(3500);
  const cdp = await ctx.newCDPSession(pg);
  const at = id => pg.evaluate(id => { const r = document.querySelector(`.sring[data-sub="${id}"] .rbox`).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }, id);
  const [x, y] = await at('la');
  const touch = (type, px, py) => cdp.send('Input.dispatchTouchEvent', {type, touchPoints: type === 'touchEnd' ? [] : [{x: px, y: py}]});
  await touch('touchStart', x, y);
  for (let i = 1; i <= 8; i++) { await touch('touchMove', x + i * 9, y - i * 14); await pg.waitForTimeout(14); }
  await touch('touchEnd');
  const v = await pg.evaluate(() => { const r = document.querySelector('.sring[data-sub="la"]'); return r.style.transform; });
  await pg.waitForTimeout(80); const a = await at('la'); await pg.waitForTimeout(300); const z = await at('la');
  console.log('moved by drag', Math.round(Math.hypot(a[0] - x, a[1] - y)), 'still flying px/300ms', Math.round(Math.hypot(z[0] - a[0], z[1] - a[1])), 'subject open', await pg.evaluate(() => !!document.querySelector('#subj:not([hidden])')));
  // one finger on the empty canvas pans; two fingers pinch
  const cam = () => pg.evaluate(() => document.getElementById('world').style.transform + ' ' + document.querySelector('.zoom .zk').textContent);
  const free = await pg.evaluate(() => { for (let y = 150; y < innerHeight - 80; y += 20) for (let x = 20; x < innerWidth - 20; x += 20) { const e = document.elementFromPoint(x, y); if (e?.id === 'rings') return [x, y]; } });
  const c0 = await cam(); await touch('touchStart', free[0], free[1]); for (let i = 1; i <= 6; i++) { await touch('touchMove', free[0] + i * 10, free[1] + i * 6); await pg.waitForTimeout(16); } await pg.waitForTimeout(200); await touch('touchEnd');
  console.log('pan', c0, '→', await cam());
  const mx = 195, my = 420, two = (d) => [{x: mx - d, y: my, id: 1}, {x: mx + d, y: my, id: 2}];
  await cdp.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: two(40)});
  for (let i = 1; i <= 8; i++) { await cdp.send('Input.dispatchTouchEvent', {type: 'touchMove', touchPoints: two(40 + i * 8)}); await pg.waitForTimeout(16); }
  await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []}); await pg.waitForTimeout(300);
  console.log('pinch', await cam());
  await pg.waitForTimeout(1500); await pg.screenshot({path: path.join(OUTROOT, 'canvas/phone-pinched.png')});
  await pg.evaluate(() => document.querySelector('.zoom .zk').click()); await pg.waitForTimeout(900);
  await pg.screenshot({path: path.join(OUTROOT, 'canvas/phone-fit.png')}); console.log('fit', await cam());
  const [tx, ty] = await at('ma'); await pg.touchscreen.tap(tx, ty); await pg.waitForTimeout(1200);
  console.log('tap opens', await pg.evaluate(() => !!document.querySelector('#subj:not([hidden])')), 'errors', errors);
  await b.close();
})();
