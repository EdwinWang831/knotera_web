// node tools/knotera/compare-check.cjs — 对照 on the demo materials: a second material in the column left of the book (about a
// third each), its page as it scrolls, swapping into the middle at the page it was on, a mark in the column taking its
// material to the middle with the mark open, the picker remembering, closing; too narrow a window, shrinking it, the
// shelf and a phone. WEBKIT=1 for WebKit.
const fs = require('fs'), path = require('path'), assert = require('node:assert/strict');
const {chromium, webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {cachedFont} = require('./fonts.cjs');
const DIR = path.join(__dirname, '..', '..'), OUT = path.join(process.env.ARTIFACT_DIR || path.join(require('os').tmpdir(), 'knotera-check'), 'compare');
fs.mkdirSync(OUT, {recursive: true});
const TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.mjs': 'text/javascript', '.png': 'image/png', '.woff2': 'font/woff2', '.svg': 'image/svg+xml'};
(async () => {
  const b = await (process.env.WEBKIT ? webkit.launch() : chromium.launch(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {}));
  const ctx = await b.newContext({viewport: {width: 1380, height: 820}});
  await ctx.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, async r => { const u = r.request().url(); try { return r.fulfill({path: cachedFont(u), contentType: u.includes('googleapis') ? 'text/css' : 'font/woff2', headers: {'access-control-allow-origin': '*'}}); } catch { return r.abort(); } });
  await ctx.route('http://duo.test/**', r => {
    const p = decodeURIComponent(new URL(r.request().url()).pathname).slice(1) || 'knotera.html', f = path.join(DIR, p);
    return fs.existsSync(f) ? r.fulfill({path: f, contentType: TYPES[path.extname(f)] || 'application/octet-stream'}) : r.fulfill({status: 404});
  });
  const p = await ctx.newPage(), errs = [];
  p.on('pageerror', e => errs.push('pageerror ' + e.message));
  const comparing = () => p.evaluate(() => document.body.classList.contains('comparing'));
  const box = sel => p.locator(sel).boundingBox();
  const head = () => p.locator('#cmp .cmphead').innerText();
  const pick = async title => { await p.click('#cmpBtn'); await p.locator('#cmpPick [data-cmp]', {hasText: title}).click(); await p.waitForTimeout(700); };
  await p.goto('http://duo.test/knotera.html'); await p.waitForTimeout(1600);

  // 1. The textbook beside the slides: three columns of about the same width, the book still whole on the page
  assert.equal(await p.locator('#cmp').isVisible(), false);
  await p.click('#cmpBtn');
  assert.match(await p.locator('#cmpPick').innerText(), /对照[\s\S]*数学分析下册 · 第一章 数项级数[\s\S]*5 页/);
  await p.locator('#cmpPick [data-cmp]').first().click(); await p.waitForTimeout(700);
  assert.ok(await comparing());
  assert.equal(await p.locator('#cmpBtn').getAttribute('aria-pressed'), 'true');
  assert.match(await head(), /数学分析下册 · 第一章 数项级数[\s\S]*第 1 \/ 5 页/);
  assert.equal(await p.locator('#cmp .cpage').count(), 5);
  const column = await box('#cmp'), device = await box('#device');
  assert.ok(Math.abs(column.width - device.width / 2) < column.width * 0.15, `a third each: column ${column.width}, half ${device.width / 2}`);
  assert.ok(column.x + column.width < device.x && device.x + device.width <= 1380, 'the column left of the book, the book inside the window');
  await p.screenshot({path: path.join(OUT, '1-open.png')});

  // 2. Scrolling the column follows its page
  await p.locator('#cmpScroll').evaluate(sc => { sc.scrollTop = sc.querySelector('.cpage[data-page="3"]').offsetTop - 14; });
  await p.waitForFunction(() => /第 3 \/ 5 页/.test(document.getElementById('cmpAt').textContent));

  // 3. A question marked in the column: the textbook takes the middle, on that page, with the question open; the slides
  //    move into the column with their marks
  const mark = p.locator('#cmp .hl[title^="疑问"]').first(), id = await mark.getAttribute('data-cmark');
  const on = await mark.evaluate(el => el.closest('.cpage').dataset.page);
  await mark.click(); await p.waitForTimeout(1100);
  assert.match(await head(), /多元函数的极限与连续[\s\S]*第 7 \/ 31 页/);
  assert.match(await p.locator('.yhead').first().innerText(), new RegExp(`你的第 ${on} 页`));
  await p.locator(`.yn.open[data-id="${id}"]`).waitFor({timeout: 5000});
  assert.ok(await p.locator('#cmp .hl').count() >= 4, 'the slides keep their marks in the column');
  await p.screenshot({path: path.join(OUT, '2-swapped.png')});

  // 4. 换到中间: the slides take the middle again at the page they were on, the textbook goes back into the column
  await p.click('[data-cmp-swap]'); await p.waitForTimeout(900);
  assert.match(await head(), new RegExp(`数学分析下册 · 第一章 数项级数[\\s\\S]*第 ${on} \\/ 5 页`));
  assert.match(await p.locator('.yhead').first().innerText(), /你的第 7 页/);

  // 5. The picker puts the last one compared first and can close the column; the book takes the whole stage again
  await p.click('#cmpBtn');
  assert.match(await p.locator('#cmpPick .prow').first().innerText(), /数学分析下册/);
  assert.equal(await p.locator('#cmpPick .prow.on').count(), 1);
  await p.locator('#cmpPick [data-cmp-off]').click(); await p.waitForTimeout(600);
  assert.equal(await comparing(), false); assert.equal(await p.locator('#cmp').isVisible(), false);
  assert.ok((await box('#device')).width > device.width * 1.3, 'the book widens again');

  // 6. Too narrow a window says so; shrinking the window closes the column; the shelf takes the whole width
  await p.setViewportSize({width: 900, height: 760}); await p.waitForTimeout(400);
  await pick('数学分析下册');
  await p.locator('#ktoast:not([hidden])', {hasText: '窗口太窄'}).waitFor();
  assert.equal(await comparing(), false);
  await p.setViewportSize({width: 1380, height: 820}); await p.waitForTimeout(400);
  await pick('数学分析下册'); assert.ok(await comparing());
  await p.setViewportSize({width: 900, height: 760}); await p.waitForTimeout(500);
  assert.equal(await comparing(), false, 'a window too narrow for three columns closes the column');
  await p.setViewportSize({width: 1380, height: 820}); await p.waitForTimeout(400);
  await pick('数学分析下册'); assert.ok(await comparing());
  await p.click('#shelfBtn'); await p.locator('.sring[data-sub]').first().waitFor(); await p.waitForTimeout(800);
  assert.equal(await comparing(), false, 'the shelf closes the column');

  // 7. A phone has no room for it
  await p.setViewportSize({width: 390, height: 844}); await p.waitForTimeout(500);
  assert.equal(await p.locator('#cmpBtn').isVisible(), false);

  console.log(`compare check (${process.env.WEBKIT ? 'webkit' : 'chromium'}): open, page, swap, mark, picker, close, narrow, shrink, shelf, phone; errors`, errs.length, errs.join(' | '));
  assert.deepEqual(errs, []);
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
