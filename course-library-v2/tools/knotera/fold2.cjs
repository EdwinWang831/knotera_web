// node tools/fold2.cjs [light|dark] — folded 取景: enter, scroll, turn, then open it again by pulling the left edge and by swiping.
const fs = require('fs'), path = require('path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {cachedFont} = require('./fonts.cjs');
const DIR = path.join(__dirname, '..', '..'), OUTROOT = process.env.ARTIFACT_DIR || path.join(require('os').tmpdir(), 'knotera-check'), OUT = path.join(OUTROOT, 'fold2'); fs.mkdirSync(OUT, {recursive: true});
const TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.mjs': 'text/javascript', '.png': 'image/png', '.woff2': 'font/woff2'};
const theme = process.argv[2] || 'light';
(async () => {
  const b = await chromium.launch({...(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {})});
  const ctx = await b.newContext({viewport: {width: 1380, height: 620}, deviceScaleFactor: 1, colorScheme: theme});
  await ctx.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, async r => { const u = r.request().url(); try { return r.fulfill({path: cachedFont(u), contentType: u.includes('googleapis') ? 'text/css' : 'font/woff2', headers: {'access-control-allow-origin': '*'}}); } catch { return r.abort(); } });
  await ctx.route('http://duo.test/**', r => {
    const p = decodeURIComponent(new URL(r.request().url()).pathname).slice(1) || 'knotera.html', f = path.join(DIR, p);
    return fs.existsSync(f) ? r.fulfill({path: f, contentType: TYPES[path.extname(f)] || 'application/octet-stream'}) : r.fulfill({status: 404});
  });
  const pg = await ctx.newPage(); let errors = 0;
  pg.on('pageerror', e => { errors++; console.log('pageerror', e.message); }); pg.on('console', m => m.type() === 'error' && (errors++, console.log('console', m.text())));
  await pg.clock.install({time: new Date('2026-09-29T09:00:00Z')});
  await pg.goto('http://duo.test/knotera.html'); await pg.waitForTimeout(1500);
  await pg.clock.pauseAt(new Date('2026-09-29T09:01:00Z')); await pg.clock.runFor(200);
  const shots = [];
  const snap = async label => { await pg.waitForTimeout(40); const f = path.join(OUT, `${theme}-${shots.length}.png`); await pg.screenshot({path: f}); shots.push({label, f}); };
  const state = () => pg.evaluate(() => ({fold: document.getElementById('foldLabel').textContent, viewing: document.body.classList.contains('viewing'), page: document.getElementById('vhead')?.textContent.slice(0, 2), leaf: document.getElementById('leafR').style.transform}));
  await pg.keyboard.press('\\'); await pg.clock.runFor(1100); await snap('合上 · 拉近前');
  await pg.clock.runFor(700); await snap('进入取景 (中途)');
  await pg.clock.runFor(1200); await pg.mouse.move(700, 300); await pg.mouse.move(705, 305); await pg.clock.runFor(50); await snap('取景 · 第 7 页');
  await pg.mouse.wheel(0, 420); await pg.clock.runFor(900); await snap('往下滑');
  await pg.keyboard.press('ArrowRight'); await pg.clock.runFor(900); await snap('→ 下一页');
  console.log('after scroll', JSON.stringify(await state()));
  // pull the left edge to the right
  const h = await pg.evaluate(() => { const r = document.getElementById('handle').getBoundingClientRect(); return {x: r.left + r.width / 2, y: r.top + r.height / 2}; });
  await pg.mouse.move(h.x, h.y); await pg.mouse.down();
  for (let i = 1; i <= 6; i++) { await pg.mouse.move(h.x + i * 30, h.y); await pg.clock.runFor(40); }
  await pg.clock.runFor(260); await snap('拉住左边缘：取景交回设备');
  for (let i = 7; i <= 22; i++) { await pg.mouse.move(h.x + i * 30, h.y); await pg.clock.runFor(20); }
  await pg.clock.runFor(60); await snap('继续往右拉：跟手打开');
  await pg.mouse.up(); await pg.clock.runFor(1500); await snap('松手');
  console.log('after pull', JSON.stringify(await state()));
  // fold again, then swipe right across the view
  await pg.keyboard.press('\\'); await pg.clock.runFor(3200);
  console.log('refolded', JSON.stringify(await state()));
  await pg.mouse.move(600, 300); await pg.mouse.down();
  for (let i = 1; i <= 24; i++) { await pg.mouse.move(600 + i * 26, 304); await pg.clock.runFor(20); }
  await pg.mouse.up(); await pg.clock.runFor(1600); await snap('在取景上向右划：打开');
  console.log('after swipe', JSON.stringify(await state()), 'errors', errors);
  const sheet = await b.newPage({viewport: {width: 1400, height: 900}});
  await sheet.setContent(`<body style="margin:0;padding:10px;background:#222;display:grid;grid-template-columns:repeat(2,684px);gap:8px;font:13px sans-serif;color:#ddd">${shots.map(s => `<figure style="margin:0"><img src="data:image/png;base64,${fs.readFileSync(s.f).toString('base64')}" style="width:684px;display:block"><figcaption>${s.label}</figcaption></figure>`).join('')}</body>`);
  await sheet.screenshot({path: path.join(OUTROOT, `fold2-${theme}.png`), fullPage: true});
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
