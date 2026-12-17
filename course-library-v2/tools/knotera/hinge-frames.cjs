// node tools/hinge-frames.cjs [light|dark] — frozen-time contact sheet of the fold (button), a free-stop drag, and the unfold.
const fs = require('fs'), path = require('path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {cachedFont} = require('./fonts.cjs');
const DIR = path.join(__dirname, '..', '..'), OUTROOT = process.env.ARTIFACT_DIR || path.join(require('os').tmpdir(), 'knotera-check'), OUT = path.join(OUTROOT, 'hinge'); fs.mkdirSync(OUT, {recursive: true});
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
  const pg = await ctx.newPage(); pg.on('pageerror', e => console.log('pageerror', e.message));
  await pg.clock.install({time: new Date('2026-09-29T09:00:00Z')});
  await pg.goto('http://duo.test/knotera.html'); await pg.waitForTimeout(1500);
  await pg.clock.pauseAt(new Date('2026-09-29T09:01:00Z')); await pg.clock.runFor(300);
  const shots = [];
  const snap = async label => { await pg.waitForTimeout(50); console.log(label, await pg.evaluate(() => ['offB', 'offF'].map(id => document.getElementById(id).style.opacity).join(' ') + ' ' + document.getElementById('leafR').style.transform + ' ' + document.body.className)); const f = path.join(OUT, `${shots.length}.png`); await pg.screenshot({path: f}); const st = await pg.evaluate(() => document.getElementById('foldLabel').textContent); shots.push({label, f}); };
  // 1. fold with the button
  await pg.click('#foldBtn');
  let t = 0;
  for (const at of [120, 240, 330, 400, 450, 520, 620, 760, 1000]) { await pg.clock.runFor(at - t); t = at; await snap(`折叠 ${at}ms`); }
  await pg.clock.runFor(1500);
  // 2. unfold with the button
  await pg.click('#foldBtn'); t = 0;
  for (const at of [80, 200, 360, 520, 700]) { await pg.clock.runFor(at - t); t = at; await snap(`展开 ${at}ms`); }
  await pg.clock.runFor(1500);
  // 3. drag the edge part-way and let go slowly: it stays
  const g = await pg.evaluate(() => { const r = document.getElementById('handle').getBoundingClientRect(); return {x: r.left + r.width / 2, y: r.top + r.height / 2}; });
  await pg.mouse.move(g.x, g.y); await pg.mouse.down();
  for (let i = 1; i <= 10; i++) { await pg.mouse.move(g.x - i * 45, g.y); await pg.clock.runFor(30); }
  await pg.clock.runFor(300); await pg.mouse.up(); await pg.clock.runFor(800);
  await snap('拖到一半慢慢松手：停住');
  console.log('p after free stop', await pg.evaluate(() => document.getElementById('leafR').style.transform));
  // 4. flick from there: it coasts into the magnet and snaps shut
  const g2 = await pg.evaluate(() => { const r = document.getElementById('handle').getBoundingClientRect(); return {x: r.left + r.width / 2, y: r.top + r.height / 2}; });
  await pg.mouse.move(g2.x, g2.y); await pg.mouse.down();
  for (let i = 1; i <= 4; i++) { await pg.mouse.move(g2.x - i * 40, g2.y); await pg.clock.runFor(16); }
  await pg.mouse.up(); await pg.clock.runFor(120); await snap('再轻轻一甩：滑向磁吸区');
  await pg.clock.runFor(1500); await snap('吸合、外屏亮起、拉近');
  const sheet = await b.newPage({viewport: {width: 1400, height: 900}});
  await sheet.setContent(`<body style="margin:0;padding:10px;background:#222;display:grid;grid-template-columns:repeat(3,456px);gap:8px;font:13px sans-serif;color:#ddd">${shots.map(s => `<figure style="margin:0"><img src="data:image/png;base64,${fs.readFileSync(s.f).toString('base64')}" style="width:456px;display:block"><figcaption>${s.label}</figcaption></figure>`).join('')}</body>`);
  await sheet.screenshot({path: path.join(OUTROOT, `hinge-sheet-${theme}.png`), fullPage: true});
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
