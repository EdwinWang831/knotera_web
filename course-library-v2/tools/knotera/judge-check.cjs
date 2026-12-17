// Run only against tools/demo_server.py with its default simulated answers.
const {chromium, webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict');
const path = require('node:path');
const url = process.env.KNOTERA_BASE || 'http://127.0.0.1:8796';
assert.match(url, /^http:\/\/127\.0\.0\.1:\d+$/, 'use a disposable local demo');

async function walk(page) {
  const next = page.locator('[data-tour="next"]');
  const card = page.locator('.yn.open[data-id="k2"]');
  await next.click();
  await card.waitFor();
  await next.click();
  await card.locator('[data-still]').click();
  await page.locator('.jtour-n', {hasText: '5 / 8'}).waitFor();
  await next.click();
  await card.locator('[data-solving]').click();
  await card.locator('form.solve textarea').press('Enter');
  await page.locator('#judgePanel').waitFor();
  await next.click();
  await next.click();
  const learner = await (await page.request.get(url + '/api/demo/learner')).json();
  assert.ok(!learner.open.some(item => item.id === 'k2'));
}

(async () => {
  for (const engine of [chromium, webkit]) {
    const browser = await engine.launch();
    try {
      for (const width of [1440, 390]) {
        const page = await browser.newPage({viewport: {width, height: 850}, reducedMotion: 'reduce'});
        const failures = [];
        page.setDefaultTimeout(10000);
        page.on('pageerror', e => failures.push(e.message));
        await page.route(/^https?:/, r => r.request().url().startsWith(url + '/') ? r.continue() : r.abort());
        page.on('request', r => { if (/\/ink(?:\/|\.mjs)/.test(r.url())) failures.push(r.url()); });
        page.on('response', r => { if (r.status() >= 400) failures.push(r.status() + ' ' + r.url()); });
        await page.goto(url, {waitUntil: 'domcontentloaded'});
        await page.locator('[data-jtour]').click();
        await page.locator('.jtour-card').waitFor();
        if (width === 1440) await walk(page);
        else await page.locator('[data-tour="skip"]').click();
        await page.locator('#jtour').waitFor({state: 'detached'});
        assert.equal(await page.locator('[data-ink-toggle], .ink-layer').count(), 0);
        assert.equal(await page.locator('#scroller .dpage').count(), 5);
        if (process.env.ARTIFACT_DIR) {
          await page.screenshot({path: path.join(process.env.ARTIFACT_DIR, engine.name() + width + '.png')});
        }
        assert.deepEqual(failures, []);
        console.log('PASS', engine.name(), width, width === 1440 ? 'full tour' : 'skip tour', 'reader without handwriting');
        await page.close();
      }
    } finally { await browser.close(); }
  }
})().catch(e => { console.error(e); process.exitCode = 1; });
