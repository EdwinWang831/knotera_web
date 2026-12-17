// node tools/fold3.cjs [light|dark] — fold (no automatic 取景), scroll the closed page, choose 取景 from the rail and back, open by swiping.
const fs = require('fs'), path = require('path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {cachedFont} = require('./fonts.cjs');
const DIR = path.join(__dirname, '..', '..'), OUTROOT = process.env.ARTIFACT_DIR || path.join(require('os').tmpdir(), 'knotera-check'), OUT = path.join(OUTROOT, 'fold3'); fs.mkdirSync(OUT, {recursive: true});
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
  const state = () => pg.evaluate(() => ({fold: document.getElementById('foldLabel').textContent, view: !document.getElementById('focus').hidden, pressed: document.getElementById('frameBtn').getAttribute('aria-pressed'), page: document.getElementById('outhead')?.textContent.slice(0, 1), scroll: Math.round(document.getElementById('outscroll').scrollTop), src: Math.round(document.getElementById('scroller').scrollTop)}));
  await pg.mouse.move(400, 300); await pg.mouse.wheel(0, 250); await pg.clock.runFor(600);
  await pg.keyboard.press('\\'); await pg.clock.runFor(3000); await snap('合上：停在整页，左侧出现「取景」');
  console.log('folded', JSON.stringify(await state()));
  await pg.mouse.move(700, 300); await pg.mouse.wheel(0, 380); await pg.clock.runFor(800); await snap('合上后直接上下滑');
  console.log('scrolled', JSON.stringify(await state()));
  await pg.click('#frameBtn'); await pg.clock.runFor(330); await snap('点「取景」· 过渡中');
  await pg.clock.runFor(900); await snap('取景');
  console.log('frame', JSON.stringify(await state()));
  await pg.mouse.wheel(0, 500); await pg.clock.runFor(900);
  await pg.click('#frameBtn'); await pg.clock.runFor(1000); await snap('再点「取景」· 回到整页');
  console.log('back', JSON.stringify(await state()));
  await pg.mouse.move(600, 300); await pg.mouse.down();
  for (let i = 1; i <= 24; i++) { await pg.mouse.move(600 + i * 28, 304); await pg.clock.runFor(18); }
  await pg.mouse.up(); await pg.clock.runFor(1600); await snap('在合上的页面上向右划：打开');
  console.log('swiped', JSON.stringify(await state()), 'errors', errors);
  const sheet = await b.newPage({viewport: {width: 1400, height: 900}});
  await sheet.setContent(`<body style="margin:0;padding:10px;background:#222;display:grid;grid-template-columns:repeat(2,684px);gap:8px;font:13px sans-serif;color:#ddd">${shots.map(s => `<figure style="margin:0"><img src="data:image/png;base64,${fs.readFileSync(s.f).toString('base64')}" style="width:684px;display:block"><figcaption>${s.label}</figcaption></figure>`).join('')}</body>`);
  await sheet.screenshot({path: path.join(OUTROOT, `fold3-${theme}.png`), fullPage: true});
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
