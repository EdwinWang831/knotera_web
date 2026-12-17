// knotera managing the real library: rename and re-categorise a material, 识别整理 for one already in a subject (set
// aside once, then done), the trash (restore, delete for good), a new subject, a question understood and opened again,
// all questions in one list, and search (names, knowledge points, your notes, and the pages' text on the server), then the
// shelf and search at phone width. Run against tools/local_server.py (temporary data, simulated model); it renames,
// trashes and deletes, so never point it at a live server.
//   python tools/local_server.py --data /tmp/knotera-check &
//   KNOTERA_BASE=http://127.0.0.1:8797 node tools/knotera/manage-check.cjs      (WEBKIT=1 for WebKit)
const {chromium, webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict'), fs = require('fs'), path = require('path');
const base = process.env.KNOTERA_BASE || 'http://127.0.0.1:8797', out = process.env.ARTIFACT_DIR || require('os').tmpdir() + '/knotera-manage';
fs.mkdirSync(out, {recursive: true});
if (!/^http:\/\/(127\.0\.0\.1|localhost)(:|\/|$)/.test(base)) throw new Error('only for a local check server');
(async () => {
  const b = await (process.env.WEBKIT ? webkit.launch() : chromium.launch(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {}));
  const p = await (await b.newContext({viewport: {width: 1380, height: 820}})).newPage(), errs = [];
  p.on('pageerror', e => errs.push('pageerror ' + e.message));
  const api = async u => (await p.request.get(base + u)).json();
  const material = async title => (await api('/api/library')).subjects.flatMap(s => s.materials.map(m => ({...m, subject: s.name}))).find(m => m.title === title);
  const toast = async text => p.locator('#ktoast:not([hidden])', {hasText: text}).waitFor({timeout: 20000});
  const subj = p.locator('#subj'), card = p.locator('#work .wcard');
  // lanterns drift, so they are never still enough for a pointer click
  const lantern = async name => { await p.locator('.sring[data-sub]', {hasText: name}).evaluate(el => el.click()); await subj.locator('h2', {hasText: name}).waitFor(); };
  const row = title => subj.locator('.mlist li:not(.medit)', {hasText: title});
  const tools = async title => { await row(title).locator('[data-mmore]').click(); await subj.locator('.medit').waitFor(); return subj.locator('.medit'); };
  const back = async () => { if (await subj.isVisible()) await subj.locator('[data-hback]').click(); await p.waitForTimeout(400); };

  await p.goto(base + '/course-library-v2/knotera.html', {waitUntil: 'networkidle'}); await p.waitForTimeout(1200);
  await p.locator('#shelfBtn').click(); await p.locator('.sring[data-sub]').first().waitFor(); await p.waitForTimeout(1500);

  // 1. Rename and re-categorise, under the material's own row.
  await lantern('分析课程');
  let t = await tools('第二讲');
  await t.locator('[name=title]').fill('第二讲 课件'); await t.locator('.mname button').click();
  await toast('已改名。');
  assert.ok(await material('第二讲 课件'), 'renamed on the server');
  assert.equal(await row('第二讲 课件').count(), 1);
  t = subj.locator('.medit');
  assert.equal(await t.locator('[data-mcat="slides"]').getAttribute('aria-pressed'), 'true');
  await t.locator('[data-mcat="board"]').click(); await toast('已归为板书。');
  assert.equal((await material('第二讲 课件')).category, 'board');
  await subj.locator('.medit [data-mcat="slides"]').click(); await toast('已归为课件。');
  assert.equal((await material('第二讲 课件')).category, 'slides');
  assert.match(await row('第二讲 课件').textContent(), /第二讲 课件课件 · 3 页 · [^页]*页⋯$/, 'the page count once');
  await p.screenshot({path: path.join(out, 'tools.png')});

  // 2. 识别整理 for a material already in a subject: set aside once, then run; it goes back by itself.
  await subj.locator('.medit [data-mprocess]').click();
  await card.locator('#wopts').waitFor({timeout: 20000});
  assert.match(await card.textContent(), /整理完成后自动更新「分析课程」里的「第二讲 课件」，不需要再归档。/);
  assert.match(await card.textContent(), /这份资料归为课件/);
  assert.equal(await card.locator('[name=make_latex]').isChecked(), false, 'slides start without a clear edition');
  assert.equal(await card.locator('[data-wskip]').count(), 0);
  await card.locator('[data-wlater]').click(); await toast('保持原样');
  assert.equal(await p.locator('#work').isHidden(), true);
  assert.equal((await api('/api/library/inbox')).items.length, 0, 'set aside, nothing waits in 待整理');
  await subj.locator('.medit [data-mprocess]').click();
  await card.locator('#wopts').waitFor({timeout: 20000});
  await card.locator('[name=qwen_proofread]').uncheck(); await card.locator('[data-wstart]').click();
  await card.locator('[data-wread]').waitFor({timeout: 60000});
  assert.match(await card.locator('.wnote').textContent(), /已更新「分析课程」里的「第二讲 课件」：补上了知识点。/);
  await card.locator('[data-wclose]').first().click(); await p.waitForTimeout(800);
  assert.ok((await material('第二讲 课件')).organization, 'organised in place');
  assert.equal(await subj.locator('.medit [data-mprocess]').count(), 0, 'no second 识别整理');

  // 3. The trash: restore one, delete another for good.
  t = await tools('极限讲义'); await t.locator('[data-mtrash]').click(); await toast('已移入废纸篓');
  assert.equal(await row('极限讲义').count(), 0);
  await back();
  assert.match(await p.locator('.sring[data-sub="tr"]').textContent(), /1 份，可以恢复/);
  await lantern('废纸篓');
  assert.match(await row('极限讲义').textContent(), /教材 · 原在「分析课程」 · 今天移入/);
  await row('极限讲义').locator('[data-trestore]').click(); await toast('已恢复到原来的科目。');
  assert.equal(await p.locator('.sring[data-sub="tr"]').count(), 0, 'an empty trash is not on the shelf');
  assert.equal(await subj.isHidden(), true);
  assert.equal((await material('极限讲义')).subject, '分析课程');
  await lantern('线性代数');
  t = await tools('线性映射'); await t.locator('[data-mtrash]').click(); await toast('已移入废纸篓');
  await back(); await lantern('废纸篓');
  const del = row('线性映射').locator('[data-tdelete]');
  await del.click(); assert.equal(await del.textContent(), '确定彻底删除？');
  await p.screenshot({path: path.join(out, 'trash.png')});
  await del.click(); await toast('已彻底删除。');
  assert.deepEqual((await api('/api/library/trash')).items, []);
  assert.equal(await material('线性映射'), undefined);

  // 4. A new subject from the shelf's header; a name already there opens that one.
  await back();
  await p.locator('[data-newsub]').click();
  await p.locator('[data-newsubform] input').fill('概率论'); await p.locator('[data-newsubform] input').press('Enter');
  await toast('已新建「概率论」。'); await subj.locator('h2', {hasText: '概率论'}).waitFor();
  assert.ok((await api('/api/library')).subjects.some(s => s.name === '概率论'));
  await back();
  await p.locator('[data-newsub]').click();
  await p.locator('[data-newsubform] input').fill('线性代数'); await p.locator('[data-newsubform] input').press('Enter');
  await toast('已经有「线性代数」了。'); await subj.locator('h2', {hasText: '线性代数'}).waitFor();
  assert.equal((await api('/api/library')).subjects.filter(s => s.name === '线性代数').length, 1);

  // 5. A question understood, with what was understood; opened again; understood by colour, keeping the conclusion.
  await back(); await lantern('分析课程'); await row('极限讲义').locator('.mrow').click();
  // marking waits until the book has unfolded
  await p.waitForFunction(() => !document.body.classList.contains('home-on') && document.getElementById('leafR').style.transform === 'rotateY(0deg)', null, {timeout: 20000});
  await p.waitForTimeout(500);
  const docId = await p.evaluate(() => document.querySelector('#src .dpage img').src.match(/documents\/([^/]+)\//)[1]);
  const marks = async () => (await api(`/api/documents/${docId}/reader-state`)).annotations;
  const pg = p.locator('#src .dpage[data-page="1"] .pgc'), box = await pg.boundingBox();
  await p.mouse.move(box.x + box.width * .1, box.y + box.height * .3); await p.mouse.down();
  await p.mouse.move(box.x + box.width * .75, box.y + box.height * .36, {steps: 6}); await p.mouse.up();
  await p.locator('.mpop [data-mark-ask]').click();
  const qbox = p.locator('.yn [data-askwrite]'); await qbox.waitFor(); await qbox.type('为什么沿每条路径都要相同？'); await qbox.press('Enter');
  await p.waitForFunction(() => !document.querySelector('.atext.writing') && document.querySelector('.yn.open .atext')?.textContent.length > 4, null, {timeout: 30000});
  assert.match(await p.locator('#yhead').textContent(), /1 个疑问/);
  await p.locator('.yn.q [data-solving]').click();
  await p.locator('.yn.q .solve textarea').fill('沿两条路径极限不同，极限就不存在'); await p.locator('.yn.q .solve textarea').press('Enter');
  await toast('记下了，这个疑问弄懂了。');
  const done = p.locator('.yn.done'); await done.waitFor();
  assert.match(await done.locator('.kind').textContent(), /已弄懂/);
  assert.match(await done.locator('.concl').textContent(), /沿两条路径极限不同，极限就不存在/);
  assert.match(await p.locator('#yhead').textContent(), /1 个已弄懂/);
  await p.waitForTimeout(800);
  let q = (await marks())[0];
  assert.equal(q.color, 'green'); assert.equal(q.comment, '为什么沿每条路径都要相同？'); assert.equal(q.understanding, '沿两条路径极限不同，极限就不存在');
  assert.ok(q.resolved > 0 && q.asks.length === 1);
  await p.screenshot({path: path.join(out, 'understood.png')});
  await done.locator('[data-reopen]').click(); await toast('这个疑问重新打开了。');
  await p.locator('.yn.q:not(.done) [data-solving]').waitFor(); await p.waitForTimeout(800);
  q = (await marks())[0]; assert.equal(q.color, 'pink'); assert.equal(q.resolved, undefined); assert.equal(q.understanding, '沿两条路径极限不同，极限就不存在');
  await p.locator('.yn.q').hover(); await p.locator('.yn.q [data-recolor="green"]').click(); await toast('记下了，这个疑问弄懂了。');
  await p.waitForTimeout(800); q = (await marks())[0];
  assert.equal(q.color, 'green'); assert.equal(q.understanding, '沿两条路径极限不同，极限就不存在', 'understood by colour keeps the conclusion');

  // 6. All questions in one list, from the shelf's header; one opens where it was asked.
  await p.locator('#shelfBtn').click(); await p.locator('.sring[data-sub]').first().waitFor(); await p.waitForTimeout(1500);
  await p.locator('.hhead [data-qall]').click();
  const qs = p.locator('#qs .qcard'); await qs.waitFor();
  assert.match(await qs.locator('header').textContent(), /0 个还没弄懂 · 1 个已弄懂/);
  assert.match(await qs.textContent(), /没有还没弄懂的疑问/);
  await qs.locator('[data-qf="done"]').click();
  assert.match(await qs.locator('.qlist').textContent(), /沿两条路径极限不同/);
  await p.screenshot({path: path.join(out, 'questions.png')});
  await qs.locator('[data-qgo]').first().click();
  await p.waitForFunction(() => !document.body.classList.contains('home-on'), null, {timeout: 20000});
  await p.locator('.yn.done.open').waitFor();

  // 7. Search: the pages' text from the server, a knowledge point, and your own conclusion; Esc closes.
  const find = async text => { await p.keyboard.press('/'); await p.locator('#findq').waitFor(); await p.locator('#findq').fill(text); };
  await p.locator('#scroller').click({position: {x: 5, y: 5}}).catch(() => {});
  await find('second lecture');
  await p.locator('#fres h3', {hasText: '正文'}).waitFor({timeout: 10000});
  assert.equal(await p.locator('#fres section', {hasText: '正文'}).locator('.fhit').count(), 3);
  assert.match(await p.locator('#fres .fhit mark').first().textContent(), /Second/i);
  await p.screenshot({path: path.join(out, 'search.png')});
  await p.locator('#fres .fhit', {hasText: 'Page 2 of the lecture'}).click();
  await p.waitForFunction(() => /你的第 2 页/.test(document.getElementById('yhead')?.textContent) && document.getElementById('subject').textContent.includes('第二讲 课件'), null, {timeout: 20000});
  await find('二元函数');
  await p.locator('#fres section', {hasText: '知识点'}).waitFor(); await p.keyboard.press('Enter');
  await p.waitForFunction(() => /你的第 4 页/.test(document.getElementById('yhead')?.textContent) && document.getElementById('subject').textContent.includes('极限讲义'), null, {timeout: 20000});
  await find('两条路径');
  await p.locator('#fres section', {hasText: '批注与疑问'}).locator('.fhit').click();
  await p.locator('.yn.done.open').waitFor();
  await find('zzzz 没有');
  await p.locator('#fres', {hasText: '没有找到「zzzz 没有」'}).waitFor({timeout: 10000});
  await p.keyboard.press('Escape'); assert.equal(await p.locator('#find').isHidden(), true);

  // 8. The shelf, a material's tools and search at phone width.
  await p.setViewportSize({width: 390, height: 844}); await p.waitForTimeout(500);
  await p.locator('#shelfBtn').click(); await p.locator('.sring[data-sub]').first().waitFor(); await p.waitForTimeout(1500);
  await lantern('分析课程'); await tools('极限讲义');
  assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'no horizontal overflow');
  await p.screenshot({path: path.join(out, 'phone-tools.png')});
  await p.locator('#findBtn').click(); await p.locator('#findq').fill('limits');
  await p.locator('#fres h3', {hasText: '正文'}).waitFor({timeout: 10000});
  assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'no horizontal overflow');
  await p.screenshot({path: path.join(out, 'phone-search.png')});

  console.log(`manage check (${process.env.WEBKIT ? 'webkit' : 'chromium'}): rename, category, 识别整理 set aside and done, trash, restore, delete, new subject, understood, reopened, question list, search, phone; errors`, errs.length, errs.join(' | '));
  assert.deepEqual(errs, []);
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
