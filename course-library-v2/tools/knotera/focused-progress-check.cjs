// Read-only browser check: navigation must move the visible focused document, including after zoom.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), assert = require('node:assert/strict');
const base = process.env.KNOTERA_BASE || 'http://127.0.0.1:8871';
(async () => {
  const browser = await chromium.launch(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {});
  try {
    const page = await browser.newPage({viewport: {width: 1440, height: 960}, reducedMotion: 'reduce'});
    const errors = []; page.on('pageerror', e => errors.push(e.message));
    if (process.env.KNOTERA_HTML) await page.route('**/knotera.html*', r => r.fulfill({body: fs.readFileSync(process.env.KNOTERA_HTML), contentType: 'text/html'}));
    // Reading must not alter the deployed library's saved positions or annotations.
    await page.route('**/api/**', r => ['GET', 'HEAD'].includes(r.request().method()) ? r.continue() : r.fulfill({status: 200, json: {ok: true, saved: true}}));
    await page.goto(base + '/course-library-v2/knotera.html', {waitUntil: 'domcontentloaded'});
    await page.waitForSelector('#scroller .dpage');
    await page.waitForTimeout(700);
    const total = +(await page.locator('#scrub').getAttribute('aria-valuemax'));
    assert.ok(total > 10, 'Use a real multi-page material');
    let rail = await page.locator('#hair').boundingBox();
    const click = async share => { rail = await page.locator('#hair').boundingBox(); await page.mouse.click(rail.x + .5, rail.y + rail.height * share); await page.waitForTimeout(500); };
    const drag = async (from, to) => {
      rail = await page.locator('#hair').boundingBox();
      await page.mouse.move(rail.x + .5, rail.y + rail.height * from); await page.mouse.down();
      await page.mouse.move(rail.x + .5, rail.y + rail.height * to, {steps: 12}); await page.mouse.up();
      await page.waitForTimeout(500);
    };
    const state = () => page.locator('.fwin').evaluate(win => {
      const pages = [...win.querySelectorAll('.crop')], center = win.scrollTop + win.clientHeight / 2;
      const current = pages.find(p => center < p.offsetTop + p.offsetHeight + 18) || pages.at(-1);
      return {scroll: win.scrollTop, visiblePage: +current.dataset.page,
        page: +document.getElementById('scrub').getAttribute('aria-valuenow'),
        notch: parseFloat(document.getElementById('hair').style.getPropertyValue('--p'))};
    });
    await click(.2);
    assert.ok(Math.abs(+(await page.locator('#scrub').getAttribute('aria-valuenow')) - (Math.floor(total * .2) + 1)) <= 1);
    await page.locator('#foldBtn').click(); await page.locator('#frameBtn').click();
    await page.waitForFunction(() => document.body.classList.contains('viewing'));
    const before = await state();
    await drag(.2, .7); const dragged = await state();
    assert.ok(dragged.scroll > before.scroll + 1000, 'Rail drag must move the visible focused viewport');
    assert.equal(dragged.visiblePage, dragged.page);
    assert.ok(Math.abs(dragged.page - (Math.floor(total * .7) + 1)) <= 1);
    assert.ok(Math.abs(dragged.notch - 70) < 1);
    await click(.3); const clicked = await state();
    assert.ok(clicked.scroll < dragged.scroll - 1000, 'Rail click must navigate the visible focused viewport');
    assert.equal(clicked.visiblePage, clicked.page);
    await page.locator('#vhead [data-source-menu]').click();
    await page.locator('#vhead [data-source-zoom="in"]').click({clickCount: 2});
    await drag(.3, .6); const zoomed = await state();
    assert.equal(zoomed.visiblePage, zoomed.page);
    assert.ok(Math.abs(zoomed.page - (Math.floor(total * .6) + 1)) <= 1, 'Rail mapping must use zoomed crop geometry');
    const frame = await page.locator('.fwin').boundingBox();
    await page.mouse.move(frame.x + frame.width / 2, frame.y + frame.height / 2); await page.mouse.wheel(0, 150);
    await page.waitForTimeout(500); const wheeled = await state();
    assert.ok(wheeled.scroll > zoomed.scroll);
    assert.ok(wheeled.notch > zoomed.notch, 'Notch must follow within-page focused scrolling');
    await page.locator('#scrub').focus(); await page.keyboard.press('Home'); await page.waitForTimeout(500);
    assert.equal((await state()).visiblePage, 1);
    await page.keyboard.press('End'); await page.waitForTimeout(500);
    assert.equal((await state()).visiblePage, total);
    await page.locator('#vhead [data-frame-close]').click();
    await page.waitForFunction(() => !document.body.classList.contains('viewing'));
    await drag(.8, .4);
    assert.ok(Math.abs(+(await page.locator('#scrub').getAttribute('aria-valuenow')) - (Math.floor(total * .4) + 1)) <= 1);
    assert.deepEqual(errors, []);
    console.log('PASS: ordinary/folded reading, focused rail drag/click, zoom, within-page progress, Home/End, exit');
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
