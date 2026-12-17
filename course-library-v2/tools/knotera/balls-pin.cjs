const fs = require('fs'), path = require('path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {cachedFont} = require('./fonts.cjs');
const DIR = path.join(__dirname, '..', '..'), OUTROOT = process.env.ARTIFACT_DIR || path.join(require('os').tmpdir(), 'knotera-check');
const TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.mjs': 'text/javascript', '.png': 'image/png'};
(async () => {
  const b = await chromium.launch({...(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {})});
  const ctx = await b.newContext({viewport: {width: 1380, height: 620}});
  await ctx.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, async r => { const u = r.request().url(); try { return r.fulfill({path: cachedFont(u), contentType: u.includes('googleapis') ? 'text/css' : 'font/woff2', headers: {'access-control-allow-origin': '*'}}); } catch { return r.abort(); } });
  await ctx.route('http://duo.test/**', r => { const p = decodeURIComponent(new URL(r.request().url()).pathname).slice(1) || 'knotera.html', f = path.join(DIR, p);
    return fs.existsSync(f) ? r.fulfill({path: f, contentType: TYPES[path.extname(f)] || 'application/octet-stream'}) : r.fulfill({status: 404}); });
  const pg = await ctx.newPage(); let errors = 0; pg.on('pageerror', e => { errors++; console.log('pageerror', e.message); });
  await pg.goto('http://duo.test/knotera.html#home'); await pg.waitForTimeout(3500);
  const all = () => pg.evaluate(() => [...document.querySelectorAll('.sring .rbox')].map(e => { const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2, r.width * 0.43]; }));
  const gap = c => { let w = 1e9; for (let i = 0; i < c.length; i++) for (let j = i + 1; j < c.length; j++) w = Math.min(w, Math.hypot(c[i][0] - c[j][0], c[i][1] - c[j][1]) - c[i][2] - c[j][2]); return Math.round(w); };
  const [ax, ay] = (await all())[0];
  await pg.mouse.move(ax, ay); await pg.mouse.down();
  // sweep hard to the right edge and grind there, then circle around
  for (let i = 1; i <= 40; i++) { await pg.mouse.move(ax + (1375 - ax) * i / 40, ay + Math.sin(i / 6) * 30); await pg.waitForTimeout(16); }
  let worst = 1e9; for (let i = 0; i < 60; i++) { await pg.mouse.move(1370 - Math.abs(Math.sin(i / 8)) * 200, 300 + Math.cos(i / 5) * 200); await pg.waitForTimeout(16); worst = Math.min(worst, gap(await all())); }
  await pg.mouse.up(); await pg.waitForTimeout(1500);
  console.log('worst gap while grinding', worst, 'after', gap(await all()), 'errors', errors);
  await b.close();
})();
