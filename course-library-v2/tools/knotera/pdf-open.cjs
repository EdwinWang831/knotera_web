// node tools/pdf-open.cjs [pdf...] — opens PDFs through the prototype's shelf (PDF.js from vendor/pdfjs); PDFs from $KNOTERA_PDF_DIR,
// captures the measurement report and the reading view.
const fs = require('fs'), path = require('path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {cachedFont} = require('./fonts.cjs');
const DIR = path.join(__dirname, '..', '..'), OUTROOT = process.env.ARTIFACT_DIR || path.join(require('os').tmpdir(), 'knotera-check'), OUT = path.join(OUTROOT, 'pdf'); fs.mkdirSync(OUT, {recursive: true});
const TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.woff2': 'font/woff2'};
const PDFS = process.env.KNOTERA_PDF_DIR || path.join(DIR, 'tests/fixtures');
const files = process.argv.slice(2).length ? process.argv.slice(2) : ['book-scan.pdf', 'paper-2col.pdf', 'slides-ch13.pdf'];
(async () => {
  const b = await chromium.launch({...(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {})});
  const ctx = await b.newContext({viewport: {width: 1380, height: 620}, deviceScaleFactor: 2});
  await ctx.route(/^https:\/\/(fonts\.(googleapis|gstatic)\.com|cdn\.jsdelivr\.net)\//, async r => { const u = r.request().url(); try { return r.fulfill({path: cachedFont(u), contentType: u.includes('googleapis') ? 'text/css' : u.endsWith('.mjs') ? 'text/javascript' : u.endsWith('.woff2') ? 'font/woff2' : 'application/octet-stream', headers: {'access-control-allow-origin': '*'}}); } catch { return r.abort(); } });
  await ctx.route('http://duo.test/**', r => { const p = decodeURIComponent(new URL(r.request().url()).pathname).slice(1) || 'knotera.html', f = path.join(DIR, p);
    return fs.existsSync(f) ? r.fulfill({path: f, contentType: TYPES[path.extname(f)] || 'application/octet-stream'}) : r.fulfill({status: 404}); });
  const pg = await ctx.newPage(); let errors = 0;
  pg.on('pageerror', e => { errors++; console.log('pageerror', e.message); }); pg.on('console', m => (m.type() === 'error' || m.type() === 'warning') && console.log('console', m.type(), m.text().slice(0, 200)));
  await pg.goto('http://duo.test/knotera.html#book'); await pg.waitForTimeout(2500);
  await pg.click('#shelfBtn'); await pg.waitForTimeout(2200); await pg.click('.sring[data-sub="ma"]', {force: true}); await pg.waitForTimeout(900); await pg.click('[data-hreport="book"]'); await pg.waitForTimeout(600);
  await pg.screenshot({path: path.join(OUT, 'report-book.png')});
  await pg.click('.rok'); await pg.waitForTimeout(300);
  for (const f of files) {
    await pg.click('#shelfBtn'); await pg.waitForTimeout(250);
    await pg.setInputFiles('#pdfFile', path.join(PDFS, f));
    await pg.waitForSelector('.rcard dl', {timeout: 90000}); await pg.waitForTimeout(600);
    await pg.screenshot({path: path.join(OUT, `report-${f}.png`)});
    console.log(f, await pg.evaluate(() => [...document.querySelectorAll('.rcard dl dd')].map(d => d.textContent).join(' | ')));
    await pg.click('[data-rread]'); await pg.waitForTimeout(1500);
    await pg.mouse.move(400, 300); await pg.mouse.wheel(0, 500); await pg.waitForTimeout(1800);
    await pg.screenshot({path: path.join(OUT, `read-${f}.png`)});
  }
  console.log('errors', errors);
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
