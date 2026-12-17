// Browser-only fixtures; API writes are intercepted so user answers and positions stay intact.
const {webkit, chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), assert = require('node:assert/strict');
const base = process.env.KNOTERA_BASE || 'http://127.0.0.1:8871';
(async () => {
  const browser = await (process.env.WEBKIT ? webkit : chromium).launch(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {});
  try {
    const page = await browser.newPage({viewport: {width: 1440, height: 900}, reducedMotion: process.env.MOTION ? 'no-preference' : 'reduce'});
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await page.route('**/api/**', r => ['GET', 'HEAD'].includes(r.request().method()) ? r.continue() : r.fulfill({status: 200, json: {ok: true, saved: true}}));
    const source = process.env.KNOTERA_HTML ? fs.readFileSync(process.env.KNOTERA_HTML, 'utf8') : await (await page.request.get(base + '/course-library-v2/knotera.html')).text();
    await page.route('**/knotera.html*', r => r.fulfill({contentType: 'text/html', body: source.replace('  useMaterial(D); setSubject();', '  window.__answerCheck={S,G,Y,render,renderCompanion,scrollToPage,getD:()=>D}; useMaterial(D); setSubject();')}));
    await page.goto(base + '/course-library-v2/knotera.html#book', {waitUntil: 'domcontentloaded'});
    await page.waitForSelector('#scroller .dpage');
    await page.evaluate(() => {
      const r = window.__answerCheck, D = r.getD(), n = D.pages[1];
      const answer = Array.from({length: 70}, (_, i) => `第 ${i + 1} 段：阅读这段原文对应的回答。`).join('\n\n');
      D.marks = [{id: 'answer-mark', page: n, color: 'pink', comment: '标记问题', rects: [{x: .2, y: .5, w: .3, h: .03}]}];
      r.S.qa = {'answer-mark': [{q: '标记问题', a: answer}]};
      r.S.pageQ = {[n]: [{id: 'answer-page', turns: [{q: '整页问题', a: answer}]}]};
      r.S.page = n; r.S.open = null; r.render();
    });
    await page.waitForTimeout(250);
    const sc = page.locator('#scroller'), card = page.locator('#yours .yn.open');
    const state = () => page.evaluate(() => {
      const sc = document.getElementById('scroller'), card = document.querySelector('#yours .yn.open'), answer = card?.querySelector('.ans');
      return {id: card?.dataset.id || null, y: card?.getBoundingClientRect().y, source: sc.scrollTop, answer: answer?.scrollTop};
    });
    const wheel = async dy => {
      const box = await sc.boundingBox();
      await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
      await page.mouse.wheel(0, dy); await page.waitForTimeout(550);
    };
    // Interacting with an answer delays its collapse. Wait for the reader's
    // actual state, including the optional animation, before testing the next step.
    const departed = () => page.locator('#yours .yn.open').waitFor({state: 'hidden', timeout: 3000});
    const openMark = async () => {
      await page.locator('#src .hl[data-mark="answer-mark"]').evaluate(el => el.scrollIntoView({block: 'center', behavior: 'instant'}));
      await page.waitForTimeout(350);
      await page.locator('#yours [data-id="answer-mark"] .qhead').click();
      await page.waitForTimeout(550);
      assert.equal((await state()).id, 'answer-mark');
    };
    await openMark();
    const before = await state();
    await wheel(10);
    const small = await state();
    assert.equal(small.id, 'answer-mark', 'Small source scroll within the passage should keep the answer');
    assert.ok(Math.abs(small.y - before.y) < 1);
    const ans = card.locator('.ans'), answerBox = await ans.boundingBox();
    await page.mouse.move(answerBox.x + answerBox.width / 2, answerBox.y + answerBox.height / 2);
    await page.mouse.wheel(0, 200); await page.waitForTimeout(250);
    const read = await state();
    assert.equal(read.id, 'answer-mark'); assert.equal(read.source, small.source); assert.ok(read.answer > 100);
    await wheel(1200); await departed();
    assert.equal((await state()).id, null, 'Scrolling the passage above the source viewport should collapse its answer');
    assert.equal(await page.locator('#yours').evaluate(el => el.classList.contains('focusing')), false);
    await openMark();
    await wheel(-1200); await departed();
    assert.equal((await state()).id, null, 'Scrolling the passage below the source viewport should collapse its answer');
    // Opening an off-screen question scrolls toward it without closing during the reveal animation.
    await page.evaluate(() => window.__answerCheck.S.open = 'answer-mark');
    await page.evaluate(() => window.__answerCheck.renderCompanion());
    await page.locator('#yours .yn.open .qhead').evaluate(el => el.click());
    await page.locator('#yours [data-id="answer-mark"] .qhead').evaluate(el => el.click());
    await page.waitForTimeout(850);
    assert.equal((await state()).id, 'answer-mark');
    // A page question stays open while any of its source page is visible, and folds after leaving the page.
    await page.evaluate(() => {
      const r = window.__answerCheck; r.S.open = null; r.scrollToPage(r.getD().pages[1], false); r.renderCompanion();
    });
    await page.waitForTimeout(300);
    await page.locator('#yours [data-id="answer-page"] .qhead').click(); await page.waitForTimeout(550);
    await wheel(80); assert.equal((await state()).id, 'answer-page');
    await wheel(1800); await departed(); assert.equal((await state()).id, null);
    assert.deepEqual(errors, []);
    if (process.env.ANSWER_SCREENSHOT) await page.screenshot({path: process.env.ANSWER_SCREENSHOT});
    console.log(`PASS ${process.env.WEBKIT ? 'WebKit' : 'Chromium'}: source scroll up/down collapses departed answers; visible passages and page questions stay open; answer scrolling is independent; off-screen reveal works; no page errors`);
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
