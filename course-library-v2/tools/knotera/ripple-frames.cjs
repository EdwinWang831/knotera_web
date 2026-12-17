// node tools/ripple-frames.cjs [light|dark] — a ripple at exact ages (frozen clock), cropped around where it starts
const fs = require('fs'), path = require('path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {cachedFont} = require('./fonts.cjs');
const DIR = path.join(__dirname, '..', '..'), OUTROOT = process.env.ARTIFACT_DIR || path.join(require('os').tmpdir(), 'knotera-check'), OUT = path.join(OUTROOT, 'ripple'); fs.mkdirSync(OUT, {recursive: true});
const TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.mjs': 'text/javascript', '.png': 'image/png'};
const theme = process.argv[2] || 'light', S = +(process.argv[3] || 0.65);
(async () => {
  const b = await chromium.launch({...(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {})});
  const ctx = await b.newContext({viewport: {width: 1380, height: 620}, deviceScaleFactor: 2, colorScheme: theme});
  await ctx.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, async r => { const u = r.request().url(); try { return r.fulfill({path: cachedFont(u), contentType: u.includes('googleapis') ? 'text/css' : 'font/woff2', headers: {'access-control-allow-origin': '*'}}); } catch { return r.abort(); } });
  await ctx.route('http://duo.test/**', r => { const p = decodeURIComponent(new URL(r.request().url()).pathname).slice(1) || 'knotera.html', f = path.join(DIR, p);
    return fs.existsSync(f) ? r.fulfill({path: f, contentType: TYPES[path.extname(f)] || 'application/octet-stream'}) : r.fulfill({status: 404}); });
  const pg = await ctx.newPage(); let errors = 0; pg.on('pageerror', e => { errors++; console.log('pageerror', e.message); });
  await pg.clock.install({time: new Date('2026-09-30T09:00:00')});
  await pg.goto('http://duo.test/knotera.html?debug#home'); await pg.waitForTimeout(2500);
  await pg.clock.pauseAt(new Date('2026-09-30T09:01:00')); await pg.mouse.move(1370, 610); await pg.clock.runFor(2000);
  // a knock-strength ripple in the empty space left of the cluster
  const c = await pg.evaluate(S => { const {DOTS, FB} = __knotera, bs = Object.values(FB.balls), x = Math.min(...bs.map(b => b.x - b.r)) - 150, y = 0;
    DOTS.lastAct = performance.now(); DOTS.ripples = [{x, y, s: S, t0: performance.now(), r0: 0, v: 430, w: 44, decay: 1.7}]; return [x, y]; }, S);
  const box = await pg.evaluate(([x, y]) => { const w = document.getElementById('world').style.transform.match(/translate\(([-\d.]+)px, ([-\d.]+)px\) scale\(([\d.]+)\)/); return [+w[1] + x * +w[3], +w[2] + y * +w[3]]; }, c);
  const shots = []; let t = 0;
  for (const at of [0, 150, 350, 600, 1000]) { await pg.clock.runFor(at - t); t = at; const f = path.join(OUT, `frames-${theme}-${at}.png`); await pg.screenshot({path: f, clip: {x: Math.max(0, box[0] - 330), y: Math.max(0, box[1] - 230), width: 660, height: 460}}); shots.push({f, label: `${at}ms`}); }
  const sheet = await b.newPage({viewport: {width: 1400, height: 900}});
  await sheet.setContent(`<body style="margin:0;padding:10px;background:#222;display:grid;grid-template-columns:repeat(3,440px);gap:8px;font:13px sans-serif;color:#ddd">${shots.map(s => `<figure style="margin:0"><img src="data:image/png;base64,${fs.readFileSync(s.f).toString('base64')}" style="width:440px;display:block"><figcaption>${s.label}</figcaption></figure>`).join('')}</body>`);
  await sheet.screenshot({path: path.join(OUTROOT, `ripple-frames-${theme}.png`), fullPage: true});
  console.log(theme, 'at', box.map(Math.round), 'errors', errors);
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
