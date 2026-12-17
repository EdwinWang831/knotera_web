// node tools/book-check.cjs [light|dark] [WxH] — the textbook: open, scrolled across a page break, a question opened, folded, 取景, shelf.
const fs = require('fs'), path = require('path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {cachedFont} = require('./fonts.cjs');
const DIR = path.join(__dirname, '..', '..'), OUTROOT = process.env.ARTIFACT_DIR || path.join(require('os').tmpdir(), 'knotera-check'), OUT = path.join(OUTROOT, 'book'); fs.mkdirSync(OUT, {recursive: true});
const TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.mjs': 'text/javascript', '.png': 'image/png', '.woff2': 'font/woff2'};
const theme = process.argv[2] || 'light', [vw, vh] = (process.argv[3] || '1380x620').split('x').map(Number), tag = `${theme}-${vw}`;
(async () => {
  const b = await chromium.launch({...(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {})});
  const ctx = await b.newContext({viewport: {width: vw, height: vh}, deviceScaleFactor: 2, colorScheme: theme});
  await ctx.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, async r => { const u = r.request().url(); try { return r.fulfill({path: cachedFont(u), contentType: u.includes('googleapis') ? 'text/css' : 'font/woff2', headers: {'access-control-allow-origin': '*'}}); } catch { return r.abort(); } });
  await ctx.route('http://duo.test/**', r => {
    const p = decodeURIComponent(new URL(r.request().url()).pathname).slice(1) || 'knotera.html', f = path.join(DIR, p);
    return fs.existsSync(f) ? r.fulfill({path: f, contentType: TYPES[path.extname(f)] || 'application/octet-stream'}) : r.fulfill({status: 404});
  });
  const pg = await ctx.newPage(); let errors = 0;
  pg.on('pageerror', e => { errors++; console.log('pageerror', e.message); }); pg.on('console', m => m.type() === 'error' && (errors++, console.log('console', m.text())));
  await pg.goto('http://duo.test/knotera.html'); await pg.waitForTimeout(1500);
  const shot = async name => { await pg.screenshot({path: path.join(OUT, `${tag}-${name}.png`)}); };
  await pg.click('#shelfBtn'); await pg.waitForTimeout(2200); await pg.click('.sring[data-sub="ma"]', {force: true}); await pg.waitForTimeout(900); await shot('0-shelf');
  await pg.click('.mrow[data-hopen="book"]'); await pg.waitForTimeout(2600); await shot('1-book-open');
  await pg.mouse.move(400, 300); for (let i = 0; i < 6; i++) { await pg.mouse.wheel(0, 180); await pg.waitForTimeout(60); } await pg.waitForTimeout(900); await shot('2-scrolled');
  await pg.evaluate(() => { const sc = document.getElementById('scroller'); sc.scrollTop = [...sc.querySelectorAll('.dpage')][3].offsetTop - 260; }); await pg.waitForTimeout(900); await shot('3-page-break');
  await pg.evaluate(() => { document.getElementById('scroller').scrollTop = [...document.querySelectorAll('#scroller .dpage')][2].offsetTop + 60; }); await pg.waitForTimeout(900);
  await pg.click('.yn[data-id="k6"] .peekans'); await pg.waitForTimeout(1200); await shot('4-question');
  const st = await pg.evaluate(() => ({ring: document.getElementById('srchead').textContent.slice(0, 1), head: document.getElementById('yhead').textContent, subject: document.getElementById('subject').textContent, pages: document.querySelectorAll('#scroller .dpage').length}));
  console.log(JSON.stringify(st));
  await pg.keyboard.press('\\'); await pg.waitForTimeout(2600); await pg.mouse.move(700, 300); await pg.mouse.move(705, 305); await shot('5-folded');
  await pg.click('#frameBtn'); await pg.waitForTimeout(1300); await pg.mouse.move(700, 310); await shot('6-frame');
  await pg.click('#frameBtn'); await pg.waitForTimeout(900);
  await pg.keyboard.press('\\'); await pg.waitForTimeout(1800);
  await pg.click('#shelfBtn'); await pg.waitForTimeout(2200); await pg.click('.sring[data-sub="ma"]', {force: true}); await pg.waitForTimeout(900); await pg.click('.mrow[data-hopen="slides"]'); await pg.waitForTimeout(2600); await shot('7-back-to-slides');
  console.log(await pg.evaluate(() => document.getElementById('subject').textContent));
  console.log(tag, 'errors', errors);
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
