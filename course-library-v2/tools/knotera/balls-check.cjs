// node tools/balls-check.cjs [light|dark] [WxH] — floating balls in real time: drift, a throw, catching under the cursor, click → subject, back
const fs = require('fs'), path = require('path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {cachedFont} = require('./fonts.cjs');
const DIR = path.join(__dirname, '..', '..'), OUTROOT = process.env.ARTIFACT_DIR || path.join(require('os').tmpdir(), 'knotera-check'), OUT = path.join(OUTROOT, 'balls'); fs.mkdirSync(OUT, {recursive: true});
const TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.mjs': 'text/javascript', '.png': 'image/png'};
const theme = process.argv[2] || 'light', [vw, vh] = (process.argv[3] || '1380x620').split('x').map(Number), tag = `${theme}-${vw}`, phone = vw < 700;
(async () => {
  const b = await chromium.launch({...(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {})});
  const ctx = await b.newContext({viewport: {width: vw, height: vh}, deviceScaleFactor: phone ? 2 : 1, colorScheme: theme, isMobile: phone, hasTouch: phone});
  await ctx.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, async r => { const u = r.request().url(); try { return r.fulfill({path: cachedFont(u), contentType: u.includes('googleapis') ? 'text/css' : 'font/woff2', headers: {'access-control-allow-origin': '*'}}); } catch { return r.abort(); } });
  await ctx.route('http://duo.test/**', r => { const p = decodeURIComponent(new URL(r.request().url()).pathname).slice(1) || 'knotera.html', f = path.join(DIR, p);
    return fs.existsSync(f) ? r.fulfill({path: f, contentType: TYPES[path.extname(f)] || 'application/octet-stream'}) : r.fulfill({status: 404}); });
  const pg = await ctx.newPage(); let errors = 0;
  pg.on('pageerror', e => { errors++; console.log('pageerror', e.message); }); pg.on('console', m => m.type() === 'error' && (errors++, console.log('console', m.text())));
  await pg.goto('http://duo.test/knotera.html'); await pg.waitForTimeout(1800);
  const shots = []; const snap = async label => { const f = path.join(OUT, `${tag}-${shots.length}.png`); await pg.screenshot({path: f}); shots.push({label, f}); };
  const centers = () => pg.evaluate(() => Object.fromEntries([...document.querySelectorAll('.sring')].map(e => { const r = e.querySelector('.rbox').getBoundingClientRect(); return [e.dataset.sub, [Math.round(r.x + r.width / 2), Math.round(r.y + r.height / 2), Math.round(r.width)]]; })));
  await pg.click('#shelfBtn'); await pg.waitForTimeout(2600); await snap('书架出现');
  const c0 = await centers(); await pg.mouse.move(5, vh - 5); await pg.waitForTimeout(4000); const c1 = await centers(); await snap('飘了 4 秒');
  console.log('drift px', Object.keys(c0).map(k => `${k}:${Math.round(Math.hypot(c1[k][0] - c0[k][0], c1[k][1] - c0[k][1]))}`).join(' '));
  // overlap check: no two discs overlap
  const ov = c => { const k = Object.keys(c); let worst = 1e9; for (let i = 0; i < k.length; i++) for (let j = i + 1; j < k.length; j++) { const a = c[k[i]], bb = c[k[j]]; worst = Math.min(worst, Math.hypot(a[0] - bb[0], a[1] - bb[1]) - 0.43 * (a[2] + bb[2])); } return Math.round(worst); };
  console.log('min gap', ov(c1));
  // throw 线性代数 at 实变函数
  if (!phone) {
    const c = await centers(), [sx, sy] = c.la, [tx, ty] = c.rv;
    await pg.mouse.move(sx, sy); await pg.mouse.down();
    const steps = 8; for (let i = 1; i <= steps; i++) { await pg.mouse.move(sx + (tx - sx) * 0.35 * i / steps, sy + (ty - sy) * 0.35 * i / steps); await pg.waitForTimeout(12); }
    await pg.mouse.up(); await pg.mouse.move(5, vh - 5);
    for (const t of [90, 180, 300, 600]) { await pg.waitForTimeout(t - (shots.at(-1).t || 0)); shots.at(-1).t = t; await snap(`扔出去 ${t}ms`); shots.at(-1).t = t; }
    await pg.waitForTimeout(1500); console.log('after throw gap', ov(await centers()), 'subject open?', await pg.evaluate(() => !!document.querySelector('#subj:not([hidden])')));
    // catch: park the cursor on 数学分析 — it should stop
    const m = (await centers()).ma; await pg.mouse.move(m[0], m[1]); await pg.waitForTimeout(400);
    const a = (await centers()).ma; await pg.waitForTimeout(1500); const z = (await centers()).ma;
    console.log('caught drift px', Math.round(Math.hypot(z[0] - a[0], z[1] - a[1]))); await snap('指住数学分析');
  }
  await pg.click('.sring[data-sub="ma"]', {force: true}); await pg.waitForTimeout(1200); await snap('打开科目');
  console.log('subject open', await pg.evaluate(() => !!document.querySelector('#subj:not([hidden])')));
  await pg.click('[data-hback]'); await pg.waitForTimeout(1200); await snap('回到所有球');
  await pg.click('.cont', {force: true}).catch(() => {});
  await pg.click('.sring[data-sub="ma"]', {force: true}); await pg.waitForTimeout(1000); await pg.click('.cont'); await pg.waitForTimeout(2400); await snap('接着读');
  await pg.click('#shelfBtn'); await pg.waitForTimeout(700); await snap('再回书架 700ms'); await pg.waitForTimeout(1800); await snap('再回书架');
  console.log(tag, 'home', await pg.evaluate(() => !document.getElementById('home').hidden), 'errors', errors);
  const sheet = await b.newPage({viewport: {width: 1400, height: 900}}); const w = phone ? 300 : 684;
  await sheet.setContent(`<body style="margin:0;padding:10px;background:#222;display:grid;grid-template-columns:repeat(${phone ? 4 : 2},${w}px);gap:8px;font:13px sans-serif;color:#ddd">${shots.map(s => `<figure style="margin:0"><img src="data:image/png;base64,${fs.readFileSync(s.f).toString('base64')}" style="width:${w}px;display:block"><figcaption>${s.label}</figcaption></figure>`).join('')}</body>`);
  await sheet.screenshot({path: path.join(OUTROOT, `balls-${tag}.png`), fullPage: true});
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
