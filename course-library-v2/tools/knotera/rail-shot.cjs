// node tools/rail-shot.cjs [light|dark] [WxH] — the margin rail in the real app: reading, hairline hover, contents, 我, shelf, AI writing.
const fs = require('fs'), path = require('path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {cachedFont} = require('./fonts.cjs');
const DIR = path.join(__dirname, '..', '..'), OUTROOT = process.env.ARTIFACT_DIR || path.join(require('os').tmpdir(), 'knotera-check'), OUT = path.join(OUTROOT, 'railshot'); fs.mkdirSync(OUT, {recursive: true});
const TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.mjs': 'text/javascript', '.png': 'image/png', '.woff2': 'font/woff2'};
const theme = process.argv[2] || 'light', [vw, vh] = (process.argv[3] || '1440x900').split('x').map(Number), phone = vw < 700, tag = `${theme}-${vw}`;
(async () => {
  const b = await chromium.launch({...(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {})});
  const ctx = await b.newContext({viewport: {width: vw, height: vh}, deviceScaleFactor: 2, colorScheme: theme, isMobile: phone, hasTouch: phone});
  await ctx.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, async r => { const u = r.request().url(); try { return r.fulfill({path: cachedFont(u), contentType: u.includes('googleapis') ? 'text/css' : 'font/woff2', headers: {'access-control-allow-origin': '*'}}); } catch { return r.abort(); } });
  await ctx.route('http://duo.test/**', r => { const p = decodeURIComponent(new URL(r.request().url()).pathname).slice(1) || 'knotera.html', f = path.join(DIR, p);
    return fs.existsSync(f) ? r.fulfill({path: f, contentType: TYPES[path.extname(f)] || 'application/octet-stream'}) : r.fulfill({status: 404}); });
  const pg = await ctx.newPage(); let errors = 0;
  pg.on('pageerror', e => { errors++; console.log('pageerror', e.message); }); pg.on('console', m => m.type() === 'error' && (errors++, console.log('console', m.text())));
  await pg.goto('http://duo.test/knotera.html'); await pg.waitForTimeout(2600);
  const snap = async (name, clip) => pg.screenshot({path: path.join(OUT, `${tag}-${name}.png`), ...(clip ? {clip} : {})});
  await snap('read');
  if (!phone) {
    const h = await pg.evaluate(() => { const r = document.getElementById('hair').getBoundingClientRect(); return {x: r.left + r.width / 2, top: r.top, h: r.height}; });
    await pg.mouse.move(h.x, h.top + h.h * (14.5 / 31)); await pg.waitForTimeout(250); await snap('hover', {x: 0, y: 0, width: 520, height: 520});
    await pg.mouse.move(h.x, h.top + h.h * (7.5 / 31)); await pg.mouse.down(); await pg.mouse.move(h.x, h.top + h.h * (8.5 / 31), {steps: 4}); await pg.mouse.up(); await pg.waitForTimeout(900);
    const after = await pg.evaluate(() => document.getElementById('scrub').getAttribute('aria-valuenow'));
    await pg.mouse.move(700, 450); await pg.click('#subject'); await pg.waitForTimeout(300); await snap('toc', {x: 0, y: 0, width: 620, height: 520});
    await pg.click('.pop .prow[data-to="10"]'); await pg.waitForTimeout(900);
    const toc = await pg.evaluate(() => document.getElementById('scrub').getAttribute('aria-valuenow'));
    await pg.click('#meBtn'); await pg.waitForTimeout(300); await snap('me', {x: 0, y: vh - 300, width: 520, height: 300});
    await pg.click('#theme'); await pg.waitForTimeout(500); await snap('me-toggled', {x: 0, y: vh - 300, width: 520, height: 300});
    await pg.click('#theme'); await pg.keyboard.press('Escape'); await pg.waitForTimeout(200);
    await pg.evaluate(() => document.getElementById('island').classList.add('live')); await pg.waitForTimeout(400); await snap('ai', {x: 0, y: 0, width: 360, height: 420});
    await pg.evaluate(() => document.getElementById('island').classList.remove('live'));
    console.log(tag, 'scrub→', after, 'toc→', toc, 'menu open', await pg.evaluate(() => !document.getElementById('meMenu').hidden));
  } else {
    await pg.tap('#meBtn'); await pg.waitForTimeout(300); await snap('me');
    await pg.tap('#meBtn'); await pg.waitForTimeout(200);
  }
  await pg.click('#shelfBtn'); await pg.waitForTimeout(2800); await snap('shelf');
  console.log(tag, 'errors', errors);
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
