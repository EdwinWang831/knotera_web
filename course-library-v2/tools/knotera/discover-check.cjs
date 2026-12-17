// knotera 发现: the shelf's button and its count, finding now, the picks with their reasons and where they came from, 收藏
// into 待整理 (without opening its card), 不感兴趣 and 撤销, the verdicts after a reload, following a new source, pausing and
// unfollowing one, the interests and schedule, and the panel at phone width. Run against tools/local_server.py: there 发现
// follows a pretend feed and listing page on the next port and the simulated model scores by title; it captures and
// changes settings, so never point it at a live server.
//   python tools/local_server.py --data /tmp/knotera-check &
//   KNOTERA_BASE=http://127.0.0.1:8797 node tools/knotera/discover-check.cjs      (WEBKIT=1 for WebKit)
const {chromium, webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict'), fs = require('fs'), path = require('path');
const base = process.env.KNOTERA_BASE || 'http://127.0.0.1:8797', out = process.env.ARTIFACT_DIR || require('os').tmpdir() + '/knotera-discover';
const site = base.replace(/:(\d+)$/, (_, p) => ':' + (+p + 1));
fs.mkdirSync(out, {recursive: true});
if (!/^http:\/\/(127\.0\.0\.1|localhost)(:|\/|$)/.test(base)) throw new Error('only for a local check server');
(async () => {
  const b = await (process.env.WEBKIT ? webkit.launch() : chromium.launch(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {}));
  const p = await (await b.newContext({viewport: {width: 1380, height: 820}})).newPage(), errs = [];
  p.on('pageerror', e => errs.push('pageerror ' + e.message));
  const api = async u => (await p.request.get(base + u)).json();
  const disc = p.locator('#disc'), btn = p.locator('[data-disc]'), up = p.locator('#upcard');
  const toast = async text => p.locator('#ktoast:not([hidden])', {hasText: text}).waitFor({timeout: 20000});
  const pick = title => disc.locator('.dpick', {hasText: title});
  await p.goto(base + '/course-library-v2/knotera.html#home', {waitUntil: 'networkidle'}); await p.locator('.sring[data-sub]').first().waitFor(); await p.waitForTimeout(1200);

  // 1. Nothing found yet: no count, and the panel says how to start.
  assert.equal(await btn.textContent(), '发现');
  await btn.click(); await disc.locator('.dcard').waitFor();
  await disc.locator('.wsub', {hasText: '还没有推荐'}).waitFor();
  assert.match(await disc.locator('header span').first().textContent(), /没有新推荐 · 每 3 天挑一次 · 还没挑过/);

  // 2. Find now: the feed's two articles about work and the listing page's one, each with its reason and source; not the launch.
  await disc.locator('[data-drun]').click();
  await p.waitForFunction(() => { const r = document.querySelector('#disc [data-drun]'); return r && !r.disabled && document.querySelector('#disc .dpick'); }, null, {timeout: 30000});
  assert.deepEqual((await disc.locator('.dpick .dt').allTextContents()).sort(), ['Automation and the labor market', 'Exposure maps for every job', 'Wages after the robots arrived']);
  assert.match(await pick('Automation').textContent(), /127\.0\.0\.1 · \d{4}-\d{2}-\d{2}模拟推荐：「Automation and the labor market」讲的是机器和工作。.*来自 Example Review/);
  assert.match(await pick('Exposure maps').textContent(), /来自 Example Notes/);
  assert.equal(await pick('Automation').locator('.dt').getAttribute('href'), site + '/essays/automation.html');
  assert.equal(await pick('Automation').locator('.dt').getAttribute('target'), '_blank');
  assert.match(await disc.locator('header span').first().textContent(), /3 篇新推荐 · 每 3 天挑一次 · 上次今天/);
  assert.equal(await btn.locator('.dcount').textContent(), '3');
  assert.match(await pick('Automation').locator('.dmaterials').textContent(), /已获取附件/);
  assert.equal(await pick('Automation').locator('.dmaterial').count(),1);
  const link=await pick('Automation').locator('.dmaterial a').first().getAttribute('href');
  assert.equal((await p.request.get(base+link)).status(),200);
  await pick('Automation').locator('[data-dsaveasset]').click();
  await toast('附件已放入待整理');
  await p.screenshot({path: path.join(out, 'picks.png')});

  // 3. 收藏: into 待整理 through the upload card; its 待整理 card does not cover the panel; the pick says so, the count drops.
  await pick('Automation').locator('[data-dkeep]').click();
  await pick('Automation').locator('.dok', {hasText: '已收藏'}).waitFor({timeout: 30000});
  assert.match(await up.textContent(), /「Automation and the labor market」已进待整理/);
  assert.equal(await p.locator('#work').isHidden(), true);
  assert.equal(await btn.locator('.dcount').textContent(), '2');
  const kept = (await api('/api/discover')).picks.find(x => x.title === 'Automation and the labor market');
  assert.deepEqual([kept.status, kept.captured], ['saved', true]);

  // 4. 不感兴趣, 撤销, and 不感兴趣 again.
  await pick('Wages after').locator('[data-ddrop]').click();
  await disc.locator('.dpick.dropped', {hasText: 'Wages after'}).waitFor();
  assert.equal(await btn.locator('.dcount').textContent(), '1');
  await disc.locator('.dpick.dropped [data-dundo]').click();
  await pick('Wages after').locator('[data-ddrop]').click();
  await disc.locator('.dpick.dropped', {hasText: 'Wages after'}).waitFor();

  // 5. After a reload the verdicts stay.
  await p.reload({waitUntil: 'networkidle'}); await p.locator('.sring[data-sub]').first().waitFor(); await p.waitForTimeout(1200);
  assert.equal(await btn.locator('.dcount').textContent(), '1');
  await btn.click(); await pick('Automation').locator('.dok').waitFor();
  assert.equal(await disc.locator('.dpick.dropped', {hasText: 'Wages after'}).count(), 1);

  // 6. Sources: the two followed, read today; follow a new feed; a page with nothing to follow says why; pause and unfollow.
  await disc.locator('[data-dtab="sources"]').click();
  assert.equal(await disc.locator('.dsrc').count(), 2);
  assert.match(await disc.locator('.dsrc', {hasText: 'Example Review'}).textContent(), /订阅源 · 127\.0\.0\.1.*今天读过 · 找到 3 篇/);
  assert.match(await disc.locator('.dsrc', {hasText: 'Example Notes'}).textContent(), /网页 · 127\.0\.0\.1.*今天读过 · 找到 2 篇/);
  await disc.locator('[data-dfollow] input').fill(site + '/more/feed.xml'); await disc.locator('[data-dfollow] input').press('Enter');
  await toast('已关注「More Essays」。'); await disc.locator('.dsrc', {hasText: 'More Essays'}).waitFor();
  assert.match(await disc.locator('.dsrc', {hasText: 'More Essays'}).textContent(), /还没读过/);
  await disc.locator('[data-dfollow] input').fill(site + '/empty.html'); await disc.locator('[data-dfollow] input').press('Enter');
  await disc.locator('.wmsg', {hasText: '没有找到文章链接'}).waitFor();
  const more = disc.locator('.dsrc', {hasText: 'More Essays'});
  await more.locator('[data-dswitch]').click();
  await disc.locator('.dsrc.paused', {hasText: 'More Essays'}).waitFor();
  assert.equal(await disc.locator('.dsrc', {hasText: 'More Essays'}).locator('[data-dswitch]').getAttribute('aria-checked'), 'false');
  await disc.locator('.dsrc', {hasText: 'More Essays'}).locator('[data-dunfollow]').click();
  assert.equal(await disc.locator('.dsrc', {hasText: 'More Essays'}).locator('[data-dunfollow]').textContent(), '不再关注？');
  await disc.locator('.dsrc', {hasText: 'More Essays'}).locator('[data-dunfollow]').click();
  await toast('不再关注「More Essays」。');
  assert.equal(await disc.locator('.dsrc').count(), 2);

  // 7. Interests and schedule.
  await disc.locator('[data-dtab="taste"]').click();
  assert.match(await disc.locator('#dint').inputValue(), /AI 对劳动力市场和经济的影响/);
  await disc.locator('#dint').fill('机器人和工资；自动化的实证研究');
  await disc.locator('[name=per_run]').selectOption('5'); await disc.locator('[name=every]').selectOption('3');
  await disc.locator('[data-dtaste] [type=submit]').click();
  await disc.locator('.dsaved', {hasText: '已保存'}).waitFor();
  assert.match(await disc.locator('header span').first().textContent(), /每 3 天挑一次/);
  const saved = await api('/api/discover');
  assert.deepEqual([saved.interests, saved.per_run, saved.every], ['机器人和工资；自动化的实证研究', 5, 3]);

  // 8. Esc closes it; at phone width it fits.
  await p.keyboard.press('Escape'); assert.equal(await disc.isHidden(), true);
  await p.setViewportSize({width: 390, height: 844}); await p.waitForTimeout(600);
  await btn.click(); await pick('Exposure maps').waitFor();
  assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'no horizontal overflow');
  // the card is redrawn once its data arrives; measure the one that stays, not the one being replaced
  let box = null; for (let i = 0; i < 30 && !box; i++) { box = await disc.locator('.dcard').boundingBox(); if (!box) await p.waitForTimeout(100); }
  assert.ok(box && box.x >= 0 && box.x + box.width <= 390, 'the panel fits');
  await p.screenshot({path: path.join(out, 'phone.png')});

  console.log(`discover check (${process.env.WEBKIT ? 'webkit' : 'chromium'}): find now, picks with reasons, 收藏, 不感兴趣 and 撤销, reload, follow, pause, unfollow, interests, phone; errors`, errs.length, errs.join(' | '));
  assert.deepEqual(errs, []);
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
