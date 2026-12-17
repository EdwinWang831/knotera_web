// knotera drawing the layout the model chose for an answer: steps (shown while written, folded to their conclusions),
// conditions checked, a self-test answered once and kept, 「问问为什么」 and next questions asked as follow-ups, a
// quotation's place lit in the book, 「标为弄懂了」 once the self-test is right, and a broken layout shown as its
// paragraphs. Run against tools/local_server.py, whose simulated model lays out an answer about 条件 and writes a
// broken one for 坏排版; it writes, so never point it at a live server.
//   python tools/local_server.py --data /tmp/knotera-check &
//   KNOTERA_BASE=http://127.0.0.1:8797 node tools/knotera/layout-check.cjs      (WEBKIT=1 for WebKit)
const {chromium, webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict'), fs = require('fs'), path = require('path');
const base = process.env.KNOTERA_BASE || 'http://127.0.0.1:8797', out = process.env.ARTIFACT_DIR || require('os').tmpdir() + '/knotera-layout';
fs.mkdirSync(out, {recursive: true});
if (!/^http:\/\/(127\.0\.0\.1|localhost)(:|\/|$)/.test(base)) throw new Error('only for a local check server');
(async () => {
  const b = await (process.env.WEBKIT ? webkit.launch() : chromium.launch(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {}));
  const p = await (await b.newContext({viewport: {width: 1380, height: 860}})).newPage(), errs = [];
  p.on('pageerror', e => errs.push('pageerror ' + e.message));
  const api = async u => (await p.request.get(base + u)).json();
  const done = text => p.waitForFunction(t => !document.querySelector('.atext.writing') && document.querySelector('.yn.open')?.textContent.includes(t), text, {timeout: 40000});
  const askId = async q => (await api('/api/studia/bootstrap')).asks.find(a => a.question === q);
  const dock = async q => { await p.locator('#dockInput').fill(q); await p.locator('#dockInput').press('Enter'); await p.locator('.atext.writing').waitFor(); };
  await p.goto(base + '/course-library-v2/knotera.html', {waitUntil: 'networkidle'}); await p.waitForTimeout(1500);
  const docId = await p.evaluate(() => document.querySelector('#src .dpage img').src.match(/documents\/([^/]+)\//)[1]);
  const marks = async () => (await (await p.request.get(`${base}/api/documents/${docId}/reader-state`)).json()).annotations;

  // 1. A question mark about a theorem's conditions: the steps show while the answer is written, the quiz and the next
  //    questions only once it is
  const pg = p.locator('#src .dpage[data-page="1"] .pgc'), box = await pg.boundingBox();
  await p.mouse.move(box.x + box.width * .1, box.y + box.height * .3); await p.mouse.down();
  await p.mouse.move(box.x + box.width * .75, box.y + box.height * .36, {steps: 6}); await p.mouse.up();
  await p.locator('.mpop [data-mark-ask]').click();
  const q1 = '这个定理的条件满足吗？', qbox = p.locator('.yn [data-askwrite]'); await qbox.waitFor(); await qbox.type(q1); await qbox.press('Enter');
  await p.waitForFunction(() => document.querySelector('.atext.writing .lay.steps .step'), null, {timeout: 20000});
  assert.equal(await p.locator('.atext.writing .qopt:not([disabled]), .atext.writing .nextq').count(), 0, 'nothing to press while it is written');
  await p.screenshot({path: path.join(out, 'writing.png')});
  await done('为什么要求闭区间');
  const card = p.locator('.yn.open');
  assert.equal(await card.locator('.lay.steps .step').count(), 3);
  assert.deepEqual(await card.locator('.lay.conds .cond').evaluateAll(l => l.map(x => x.className)), ['cond met', 'cond unmet', 'cond unknown']);
  assert.match(await card.locator('.lay.conds .layhead').textContent(), /定理 1.*1 条满足 · 1 条不满足 · 1 条无法判断/);
  assert.equal(await card.locator('.lay.quiz .qopt:not([disabled])').count(), 2);
  assert.deepEqual(await card.locator('.lay.next .nextq').allTextContents(), ['举一个一致收敛的例子', '为什么要求闭区间']);
  assert.deepEqual(await card.locator('.aref').allTextContents(), ['第 1 页', '第 1 页'], 'both [[1]] link the verified quotation');
  assert.ok(!(await card.locator('.atext').textContent()).includes('::'), 'no markers left in the page');
  await p.screenshot({path: path.join(out, 'answer.png')});

  // 2. Steps fold to their conclusions, and one step on its own
  await card.locator('[data-fold]').click();
  assert.equal(await card.locator('.lay.steps.folded').count(), 1); assert.equal(await card.locator('.stepbody:visible').count(), 0);
  await p.screenshot({path: path.join(out, 'folded.png')});
  await card.locator('[data-fold]').click();
  assert.equal(await card.locator('.stepbody:visible').count(), 3);
  await card.locator('[data-step="steps0.1"]').click();
  assert.equal(await card.locator('.step.closed').count(), 1); assert.equal(await card.locator('.stepbody:visible').count(), 2);
  await card.locator('[data-step="steps0.1"]').press('Enter');
  assert.equal(await card.locator('.step.closed').count(), 0, 'Enter opens it again');

  // 3. A quotation link lights its passage on the page
  await card.locator('.aref').first().click();
  await p.locator('#src .dpage[data-page="1"] .qflash').waitFor();

  // 4. The self-test, answered right: kept on the server; the question mark can be marked understood from here
  await card.locator('.lay.quiz .qopt[data-choice="1"]').click();
  await card.locator('.qexp.ok').waitFor();
  assert.equal(await card.locator('.qopt[disabled]').count(), 2, 'answered once');
  assert.deepEqual((await askId(q1)).choices, {'0.0': 1});
  await p.screenshot({path: path.join(out, 'quiz-right.png')});
  await card.locator('[data-settle]').click();
  await p.locator('.solve textarea').fill('一致收敛才保证极限函数连续'); await p.locator('.solve textarea').press('Enter');
  await p.waitForTimeout(700);
  const settled = (await marks()).find(m => m.comment === q1);
  assert.equal(settled.color, 'green'); assert.equal(settled.understanding, '一致收敛才保证极限函数连续');

  // 5. After a reload: the excerpt reads as prose, and the self-test is still answered
  await p.reload({waitUntil: 'networkidle'}); await p.waitForTimeout(1500);
  const peek = p.locator('.yn.q', {hasText: q1}).locator('.peekans .ex');
  assert.match(await peek.textContent(), /^先看结论/); assert.ok(!(await peek.textContent()).includes('::'));
  await peek.click(); await p.locator('.yn.open .qexp.ok').waitFor();
  assert.equal(await p.locator('.yn.open .qopt.right[disabled]').count(), 1);
  assert.equal(await p.locator('.yn.open [data-settle]').count(), 0, 'already understood');

  // 6. Answered wrong: the right one and the explanation show, and 「问问为什么」 asks it as a follow-up; the next
  //    questions then belong to the latest answer only
  const q2 = '再看一次定理的条件';
  await dock(q2); await done('为什么要求闭区间');
  await p.locator('.yn.open .qopt[data-choice="0"]').click();
  await p.locator('.yn.open .qexp.no').waitFor();
  assert.match(await p.locator('.yn.open .qexp.no').textContent(), /正确答案是 B/);
  assert.deepEqual((await askId(q2)).choices, {'0.0': 0});
  await p.screenshot({path: path.join(out, 'quiz-wrong.png')});
  await p.locator('.yn.open .qwhy').click();
  await p.waitForFunction(() => document.querySelectorAll('.yn.open .atext').length === 2 && !document.querySelector('.atext.writing'), null, {timeout: 40000});
  assert.match(await p.locator('.yn.open .fq').last().textContent(), /自测题「.*」我选了 A（一致收敛），为什么不对？/);
  assert.equal(await p.locator('.yn.open .nextq').count(), 0, 'next questions only under the latest answer');
  assert.equal(await p.locator('.yn.open .qwhy').count(), 0);
  assert.equal(await p.locator('.yn.open .qexp.no').count(), 1, 'the answer stays');

  // 7. A next question, asked with one press
  await dock('第三次问条件'); await done('为什么要求闭区间');
  await p.locator('.yn.open .nextq').first().click();
  await p.waitForFunction(() => document.querySelectorAll('.yn.open .atext').length === 2 && !document.querySelector('.atext.writing'), null, {timeout: 40000});
  assert.equal(await p.locator('.yn.open .fq').last().textContent(), '举一个一致收敛的例子');

  // 8. A layout the reader cannot be shown as written: a quiz without a key is left out, a component left open is
  //    shown as its paragraphs
  await dock('坏排版的回答'); await done('这一步之后没有结束行');
  const broken = p.locator('.yn.open .atext').last();
  assert.equal(await broken.locator('.lay').count(), 0);
  assert.ok(!(await broken.textContent()).includes('没有正确选项的题'), 'the quiz without a key is not shown');
  assert.ok((await broken.textContent()).includes('只有一步'));
  await p.screenshot({path: path.join(out, 'broken.png')});

  console.log(`layout check (${process.env.WEBKIT ? 'webkit' : 'chromium'}): steps while written, conditions, quiz kept and settled, why and next as follow-ups, quotation lit, folding, after reload, broken layout; errors`, errs.length, errs.join(' | '));
  assert.deepEqual(errs, []);
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
