// knotera and the review that follows an answer: a hard answer is readable at once with 「正在复核…」 under it; a review
// that finds nothing leaves no trace; one that raises an issue shows it with 「按复核意见修改」, which asks the revision as
// a follow-up (the reviewed answer stays); after a reload the states remain. Run against tools/local_server.py, whose
// simulated decision model calls 证明 questions hard and whose simulated review raises an issue for 有误; it writes,
// so never point it at a live server.
//   python tools/local_server.py --data /tmp/knotera-check &
//   KNOTERA_BASE=http://127.0.0.1:8797 node tools/knotera/review-check.cjs      (WEBKIT=1 for WebKit)
const {chromium, webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict'), fs = require('fs'), path = require('path');
const base = process.env.KNOTERA_BASE || 'http://127.0.0.1:8797', out = process.env.ARTIFACT_DIR || require('os').tmpdir() + '/knotera-review';
fs.mkdirSync(out, {recursive: true});
if (!/^http:\/\/(127\.0\.0\.1|localhost)(:|\/|$)/.test(base)) throw new Error('only for a local check server');
(async () => {
  const b = await (process.env.WEBKIT ? webkit.launch() : chromium.launch(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {}));
  const p = await (await b.newContext({viewport: {width: 1380, height: 860}})).newPage(), errs = [];
  p.on('pageerror', e => errs.push('pageerror ' + e.message));
  const api = async u => (await p.request.get(base + u)).json();
  const card = q => p.locator('.yn.open', {hasText: q});
  const answered = async q => p.waitForFunction(q => { const c = [...document.querySelectorAll('.yn.open')].find(c => c.textContent.includes(q));
    return c && !c.querySelector('.atext.writing') && c.querySelector('.atext')?.textContent.includes('第三步'); }, q, {timeout: 30000});
  const askPage = async q => { await p.locator('#dockInput').fill(q); await p.locator('#dockInput').press('Enter'); await answered(q); return card(q); };
  const askId = async q => (await api('/api/studia/bootstrap')).asks.find(a => a.question === q).id;
  await p.goto(base + '/course-library-v2/knotera.html', {waitUntil: 'networkidle'}); await p.waitForTimeout(1500);

  // 1. A hard question: its answer is readable while the review runs; nothing remains of a review that finds nothing
  const q1 = '证明这一步为什么成立？', c1 = await askPage(q1);
  await c1.locator('.rvw', {hasText: '正在复核'}).waitFor({timeout: 3000});
  await c1.locator('.rvw').waitFor({state: 'detached', timeout: 15000});
  assert.equal((await api(`/api/memory/asks/${await askId(q1)}/review`)).status, 'accept');

  // 2. One that raises an issue: shown with its button; the answer under review is untouched
  const q2 = '证明这里有误吗？', c2 = await askPage(q2);
  const box = c2.locator('.rvbox');
  await box.waitFor({timeout: 15000});
  assert.match(await box.textContent(), /复核意见.*第二步缺少一致收敛的条件/);
  const first = await c2.locator('.atext').first().textContent();
  await p.screenshot({path: path.join(out, 'issue.png')});
  await box.locator('[data-revise]').click();
  await p.waitForFunction(q => { const c = [...document.querySelectorAll('.yn.open')].find(c => c.textContent.includes(q));
    return c && c.querySelectorAll('.atext').length === 2 && !c.querySelector('.atext.writing'); }, q2, {timeout: 30000});
  assert.equal(await c2.locator('.atext').first().textContent(), first, 'the reviewed answer stays');
  assert.match(await c2.locator('.fq').last().textContent(), /按复核意见修改/);
  await c2.locator('.rvw', {hasText: '已按复核意见修改，见下方'}).waitFor();
  await c2.locator('.rvw', {hasText: '修改后没有再复核'}).waitFor();
  const reviewed = await api(`/api/memory/asks/${await askId(q2)}/review`);
  assert.equal(reviewed.status, 'revised'); assert.ok(reviewed.revised_by);
  await p.screenshot({path: path.join(out, 'revised.png')});

  // 3. After a reload, opened again: the same states
  await p.reload({waitUntil: 'networkidle'}); await p.waitForTimeout(1500);
  await p.locator('.yn.q', {hasText: q2}).locator('.peekans, .qhead').first().click();
  await card(q2).locator('.rvw', {hasText: '已按复核意见修改，见下方'}).waitFor({timeout: 10000});
  assert.equal(await card(q2).locator('[data-revise]').count(), 0, 'revised once');

  console.log(`review check (${process.env.WEBKIT ? 'webkit' : 'chromium'}): answer before review, quiet acceptance, issue and revision as a follow-up, after reload; errors`, errs.length, errs.join(' | '));
  assert.deepEqual(errs, []);
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
