// node tools/knotera/bundle-check.cjs [bundle.html] — the single file from bundle.cjs, opened from disk: detection runs (no preset fallback warning) and the report opens
const path = require('path'), os = require('os'), assert = require('node:assert/strict');
const FILE = process.argv[2] || path.join(os.tmpdir(), 'knotera-fold.html'), PDFS = process.env.KNOTERA_PDF_DIR;
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {cachedFont} = require('./fonts.cjs');
(async () => {
  const b = await chromium.launch({...(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {})});
  const ctx = await b.newContext({viewport: {width: 1380, height: 620}});
  await ctx.route(/^https:\/\/(fonts\.(googleapis|gstatic)\.com|cdn\.jsdelivr\.net)\//, async r => { const u = r.request().url(); try { return r.fulfill({path: cachedFont(u), contentType: u.includes('googleapis') ? 'text/css' : u.endsWith('.mjs') ? 'text/javascript' : 'application/octet-stream', headers: {'access-control-allow-origin': '*'}}); } catch { return r.abort(); } });
  const pg = await ctx.newPage(); let bad = 0;
  pg.on('pageerror', e => { bad++; console.log('pageerror', e.message); }); pg.on('console', m => { if (m.type() === 'warning' || m.type() === 'error') { bad++; console.log(m.type(), m.text()); } });
  await pg.goto('file://' + FILE + '#book'); await pg.locator('#scroller .dpage').first().waitFor();
  assert.equal(await pg.locator('[data-ink-toggle]').count(), 0);
  await pg.click('#shelfBtn'); await pg.waitForTimeout(2200); await pg.click('.sring[data-sub="ma"]', {force: true}); await pg.waitForTimeout(900); await pg.click('[data-hreport="book"]'); await pg.waitForTimeout(500);
  const report = await pg.locator('.rcard dl dd').first().innerText();
  assert.ok(report.trim()); console.log(report);
  await pg.keyboard.press('Escape'); await pg.waitForTimeout(300);
  if (!PDFS) { console.log('skip PDF import: set KNOTERA_PDF_DIR to a folder with book-scan.pdf', 'problems', bad); await b.close(); assert.equal(bad, 0); return; }
  await pg.setInputFiles('#pdfFile', path.join(PDFS, 'book-scan.pdf'));
  await pg.waitForSelector('.rcard dl', {timeout: 60000});
  console.log(await pg.evaluate(() => document.querySelector('.rcard dl dd')?.textContent), 'problems', bad);
  await pg.click('[data-rread]'); await pg.waitForTimeout(2600);
  console.log(await pg.evaluate(() => ({home: !document.getElementById('home').hidden, subject: document.getElementById('subject').textContent, fold: document.getElementById('foldLabel').textContent})), 'problems', bad);
  await b.close(); assert.equal(bad, 0);
})();
