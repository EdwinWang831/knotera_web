// node tools/yours-check.cjs [light|dark] — the right half: rest, hover, open a question, ask from the bar (mid-stream), follow up, page 4.
const fs = require('fs'), path = require('path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {cachedFont} = require('./fonts.cjs');
const DIR = path.join(__dirname, '..', '..'), OUTROOT = process.env.ARTIFACT_DIR || path.join(require('os').tmpdir(), 'knotera-check'), OUT = path.join(OUTROOT, 'yours'); fs.mkdirSync(OUT, {recursive: true});
const TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.mjs': 'text/javascript', '.png': 'image/png', '.woff2': 'font/woff2'};
const theme = process.argv[2] || 'light';
(async () => {
  const b = await chromium.launch({...(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {})});
  const ctx = await b.newContext({viewport: {width: 1380, height: 620}, deviceScaleFactor: 2, colorScheme: theme});
  await ctx.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, async r => { const u = r.request().url(); try { return r.fulfill({path: cachedFont(u), contentType: u.includes('googleapis') ? 'text/css' : 'font/woff2', headers: {'access-control-allow-origin': '*'}}); } catch { return r.abort(); } });
  await ctx.route('http://duo.test/**', r => {
    const p = decodeURIComponent(new URL(r.request().url()).pathname).slice(1) || 'knotera.html', f = path.join(DIR, p);
    return fs.existsSync(f) ? r.fulfill({path: f, contentType: TYPES[path.extname(f)] || 'application/octet-stream'}) : r.fulfill({status: 404});
  });
  const pg = await ctx.newPage(); let errors = 0;
  pg.on('pageerror', e => { errors++; console.log('pageerror', e.message); }); pg.on('console', m => m.type() === 'error' && (errors++, console.log('console', m.text())));
  await pg.goto('http://duo.test/knotera.html'); await pg.waitForTimeout(1600);
  const shot = async name => { await pg.screenshot({path: path.join(OUT, `${theme}-${name}.png`)}); };
  await shot('1-rest');
  await pg.hover('.yn[data-id="m5"]'); await pg.waitForTimeout(400); await shot('2-hover');
  await pg.click('.peekans[data-open="m6"]'); await pg.waitForTimeout(700); await pg.mouse.move(1300, 590); await pg.waitForTimeout(300); await shot('3-open');
  await pg.fill('.yn[data-id="m6"] .follow input', '为什么取 δ=2√ε？'); await pg.keyboard.press('Enter'); await pg.waitForTimeout(1500); await shot('4-follow-streaming');
  await pg.waitForTimeout(5000); await shot('5-follow-done');
  await pg.click('.yn[data-id="m6"] .qhead'); await pg.waitForTimeout(700);
  await pg.fill('#dockInput', '这一页的两个例子有什么联系？'); await pg.keyboard.press('Enter'); await pg.waitForTimeout(1300); await shot('6-dock-streaming');
  await pg.waitForTimeout(4000);
  await pg.keyboard.press('ArrowLeft'); await pg.keyboard.press('ArrowLeft'); await pg.keyboard.press('ArrowLeft'); await pg.waitForTimeout(600);
  await shot('7-page4');
  await pg.click('.ytext.blank'); await pg.keyboard.type('这里就是 M 到 M0 的距离'); await pg.waitForTimeout(300); await shot('8-writing');
  await pg.keyboard.press('Enter'); await pg.waitForTimeout(500); await shot('9-written');
  console.log(theme, 'errors', errors);
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
