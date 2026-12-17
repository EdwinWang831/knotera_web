// node tools/balls-push.cjs — hold 数学分析 with the mouse and ram it into 线性代数; log how the other ball reacts
const fs = require('fs'), path = require('path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {cachedFont} = require('./fonts.cjs');
const DIR = path.join(__dirname, '..', '..'), OUTROOT = process.env.ARTIFACT_DIR || path.join(require('os').tmpdir(), 'knotera-check'), OUT = path.join(OUTROOT, 'balls'); fs.mkdirSync(OUT, {recursive: true});
const TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.mjs': 'text/javascript', '.png': 'image/png'};
const speed = +(process.argv[2] || 600);   // px/s of the hand
(async () => {
  const b = await chromium.launch({...(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {})});
  const ctx = await b.newContext({viewport: {width: 1380, height: 620}});
  await ctx.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, async r => { const u = r.request().url(); try { return r.fulfill({path: cachedFont(u), contentType: u.includes('googleapis') ? 'text/css' : 'font/woff2', headers: {'access-control-allow-origin': '*'}}); } catch { return r.abort(); } });
  await ctx.route('http://duo.test/**', r => { const p = decodeURIComponent(new URL(r.request().url()).pathname).slice(1) || 'knotera.html', f = path.join(DIR, p);
    return fs.existsSync(f) ? r.fulfill({path: f, contentType: TYPES[path.extname(f)] || 'application/octet-stream'}) : r.fulfill({status: 404}); });
  const pg = await ctx.newPage(); let errors = 0; pg.on('pageerror', e => { errors++; console.log('pageerror', e.message); });
  await pg.goto('http://duo.test/knotera.html#home'); await pg.waitForTimeout(3500);
  const at = id => pg.evaluate(id => { const r = document.querySelector(`.sring[data-sub="${id}"] .rbox`).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }, id);
  const [ax, ay] = await at('ma'), [bx, by] = await at('la');
  await pg.mouse.move(ax, ay); await pg.mouse.down();
  // steady push straight through where 线性代数 is, then hold still (button still down)
  const d = Math.hypot(bx - ax, by - ay), ux = (bx - ax) / d, uy = (by - ay) / d, len = d + 60, n = Math.round(len / speed * 60);
  const shots = []; const log = [];
  for (let i = 1; i <= n; i++) {
    await pg.mouse.move(ax + ux * len * i / n, ay + uy * len * i / n); await pg.waitForTimeout(16);
    if (i % Math.max(1, Math.round(n / 4)) === 0) { console.log('held?', await pg.evaluate(() => [...document.querySelectorAll('.sring.held')].map(e => e.dataset.sub + ' meta=' + getComputedStyle(e.querySelector('.rmeta')).opacity).join() || 'none')); const f = path.join(OUT, `push-${speed}-${shots.length}.png`); await pg.screenshot({path: f}); shots.push(f); }
  }
  const p0 = await at('la'); await pg.waitForTimeout(250); const p1 = await at('la');
  const m = await at('ma');
  log.push(`la moved ${Math.round(Math.hypot(p0[0] - bx, p0[1] - by))}px while pushed, then ${Math.round(Math.hypot(p1[0] - p0[0], p1[1] - p0[1]))}px in 250ms after the hand stopped`);
  log.push(`gap between them ${Math.round(Math.hypot(m[0] - p1[0], m[1] - p1[1]))}px (touching ≈ ${Math.round(0.86 * 220 + 8)})`);
  await pg.mouse.up();
  const f = path.join(OUT, `push-${speed}-${shots.length}.png`); await pg.waitForTimeout(300); await pg.screenshot({path: f}); shots.push(f);
  console.log(speed, log.join(' · '), 'subject', await pg.evaluate(() => !!document.querySelector('#subj:not([hidden])')), 'errors', errors);
  console.log(shots.join(' '));
  await b.close();
})();
