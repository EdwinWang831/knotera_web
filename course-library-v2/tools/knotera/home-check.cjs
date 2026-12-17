// node tools/home-check.cjs [light|dark] [WxH] — reading → 书架 (frames), rings, a subject opened, a material opened back (frames).
const fs = require('fs'), path = require('path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {cachedFont} = require('./fonts.cjs');
const DIR = path.join(__dirname, '..', '..'), OUTROOT = process.env.ARTIFACT_DIR || path.join(require('os').tmpdir(), 'knotera-check'), OUT = path.join(OUTROOT, 'home'); fs.mkdirSync(OUT, {recursive: true});
const TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.mjs': 'text/javascript', '.png': 'image/png', '.woff2': 'font/woff2'};
const theme = process.argv[2] || 'light', [vw, vh] = (process.argv[3] || '1380x620').split('x').map(Number), tag = `${theme}-${vw}`;
(async () => {
  const b = await chromium.launch({...(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {})});
  const phone = vw < 700;
  const ctx = await b.newContext({viewport: {width: vw, height: vh}, deviceScaleFactor: phone ? 2 : 1, colorScheme: theme, isMobile: phone, hasTouch: phone});
  await ctx.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, async r => { const u = r.request().url(); try { return r.fulfill({path: cachedFont(u), contentType: u.includes('googleapis') ? 'text/css' : 'font/woff2', headers: {'access-control-allow-origin': '*'}}); } catch { return r.abort(); } });
  await ctx.route('http://duo.test/**', r => { const p = decodeURIComponent(new URL(r.request().url()).pathname).slice(1) || 'knotera.html', f = path.join(DIR, p);
    return fs.existsSync(f) ? r.fulfill({path: f, contentType: TYPES[path.extname(f)] || 'application/octet-stream'}) : r.fulfill({status: 404}); });
  const pg = await ctx.newPage(); let errors = 0;
  pg.on('pageerror', e => { errors++; console.log('pageerror', e.message); }); pg.on('console', m => m.type() === 'error' && (errors++, console.log('console', m.text())));
  await pg.clock.install({time: new Date('2026-09-29T09:00:00')});
  await pg.goto('http://duo.test/knotera.html'); await pg.waitForTimeout(2500);
  await pg.clock.pauseAt(new Date('2026-09-29T09:01:00')); await pg.clock.runFor(200);
  const shots = []; let t = 0;
  const snap = async label => { await pg.waitForTimeout(60); const f = path.join(OUT, `${tag}-${shots.length}.png`); await pg.screenshot({path: f}); shots.push({label, f}); };
  await snap('阅读中');
  await pg.click('#shelfBtn');
  for (const at of [300, 650, 900, 1100, 1300, 2600]) { await pg.clock.runFor(at - t); t = at; await snap(`点书架 ${at}ms`); }
  await pg.clock.runFor(1500);
  await pg.hover('.sring[data-sub="ma"]'); await pg.clock.runFor(500); await snap('书架 · 指到数学分析');
  await pg.click('.sring[data-sub="ma"]'); t = 0;
  for (const at of [180, 900]) { await pg.clock.runFor(at - t); t = at; await snap(`打开科目 ${at}ms`); }
  await pg.hover('.mlist li[data-i="1"] .mrow'); await pg.clock.runFor(400); await snap('指到第 2 份资料');
  await pg.click('.mlist li[data-i="1"] .mrow'); t = 0;
  for (const at of [200, 420, 700, 1400, 2400]) { await pg.clock.runFor(at - t); t = at; await snap(`打开教材 ${at}ms`); }
  const st = await pg.evaluate(() => ({subject: document.getElementById('subject').textContent, fold: document.getElementById('foldLabel').textContent, home: !document.getElementById('home').hidden, page: document.getElementById('srchead')?.textContent.slice(0, 2)}));
  console.log(tag, JSON.stringify(st), 'errors', errors);
  const sheet = await b.newPage({viewport: {width: 1400, height: 900}});
  const w = phone ? 300 : 684;
  await sheet.setContent(`<body style="margin:0;padding:10px;background:#222;display:grid;grid-template-columns:repeat(${phone ? 4 : 2},${w}px);gap:8px;font:13px sans-serif;color:#ddd">${shots.map(s => `<figure style="margin:0"><img src="data:image/png;base64,${fs.readFileSync(s.f).toString('base64')}" style="width:${w}px;display:block"><figcaption>${s.label}</figcaption></figure>`).join('')}</body>`);
  await sheet.screenshot({path: path.join(OUTROOT, `home-${tag}.png`), fullPage: true});
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
