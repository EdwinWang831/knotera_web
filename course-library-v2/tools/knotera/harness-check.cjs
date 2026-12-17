// knotera on the real library: marking, notes, a streamed answer and a follow-up, recolour, delete, and the reading
// place and conversations surviving a reload. Run against tools/local_server.py (temporary data, simulated
// model); it writes, so never point it at a live server.
//   python tools/local_server.py --data /tmp/knotera-check &
//   KNOTERA_BASE=http://127.0.0.1:8797 node tools/knotera/live-check.cjs      (WEBKIT=1 for WebKit)
const {chromium, webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright'); const assert = require('node:assert/strict'), fs = require('fs');
const base = process.env.KNOTERA_BASE || 'http://127.0.0.1:8797', out = process.env.ARTIFACT_DIR || require('os').tmpdir() + '/knotera-live';
fs.mkdirSync(out, {recursive: true});
if (!/^http:\/\/(127\.0\.0\.1|localhost)(:|\/|$)/.test(base)) throw new Error('only for a local check server');
(async () => {
  const b = await (process.env.WEBKIT ? webkit.launch() : chromium.launch(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {})), p = await (await b.newContext({viewport: {width: 1380, height: 820}})).newPage(), errs = [];
  p.on('pageerror', e => errs.push('pageerror ' + e.message + ' ' + e.stack));
  const api = async u => (await p.request.get(base + u)).json();
  await p.goto(base + '/course-library-v2/knotera.html', {waitUntil: 'networkidle'}); await p.waitForTimeout(1500);
  const docId = await p.evaluate(() => document.querySelector('#src .dpage img').src.match(/documents\/([^/]+)\//)[1]);
  const state = async () => (await p.request.get(`${base}/api/documents/${docId}/reader-state`)).json().catch(() => null);
  // 1. drag a box on page 1
  const pg = p.locator('#src .dpage[data-page="1"] .pgc'), box = await pg.boundingBox();
  const drag = async (x0, y0, x1, y1) => { await p.mouse.move(box.x + box.width * x0, box.y + box.height * y0); await p.mouse.down(); await p.mouse.move(box.x + box.width * x1, box.y + box.height * y1, {steps: 6}); await p.mouse.up(); };
  await drag(.1, .14, .7, .2);
  await p.locator('.mpop').waitFor(); await p.screenshot({path: out + '/pop.png'});
  await p.locator('.mpop [data-mark-as="yellow"]').click();
  const note = p.locator('.yn [data-write]').first(); await note.waitFor();
  await note.type('极限与路径无关'); await note.press('Enter');
  await p.waitForTimeout(800);
  let st = await state(); assert.equal(st.annotations.length, 1); assert.equal(st.annotations[0].comment, '极限与路径无关'); assert.equal(st.annotations[0].color, 'yellow');

  // 2. a question mark: write the question, Enter streams an answer
  await drag(.1, .3, .75, .36); await p.locator('.mpop [data-mark-ask]').click();
  const qbox = p.locator('.yn [data-askwrite]'); await qbox.waitFor(); await qbox.type('为什么沿每条路径都要相同？');
  await qbox.press('Enter');
  await p.locator('.atext.writing').waitFor();
  await p.waitForFunction(() => document.querySelector('.atext.writing')?.textContent.length > 4, null, {timeout: 20000});   // text arrives while it is written
  await p.screenshot({path: out + '/streaming.png'});
  await p.waitForFunction(() => !document.querySelector('.atext.writing') && document.querySelector('.yn.open .atext')?.textContent.includes('第三步'), null, {timeout: 30000});

  await p.screenshot({path: out + '/answered.png'});
  // follow-up in the same thread
  await p.locator('.yn.open .follow input').fill('再举一个反例'); await p.locator('.yn.open .follow input').press('Enter');
  await p.waitForFunction(() => document.querySelectorAll('.yn.open .atext').length === 2 && !document.querySelector('.atext.writing'), null, {timeout: 30000});
  st = await state(); const q = st.annotations.find(a => a.color === 'pink'); assert.equal(q.comment, '为什么沿每条路径都要相同？'); assert.equal(q.asks.length, 1);
  assert.equal((await api('/api/memory/ask/history?doc_id=' + docId)).items.length, 2);
  // 3. recolor the note to blue, delete it
  await p.locator('.yn:not(.q)', {hasText: '极限与路径无关'}).hover(); await p.locator('.yn:not(.q)', {hasText: '极限与路径无关'}).locator('[data-recolor="blue"]').click();
  await p.waitForTimeout(600); st = await state(); assert.equal(st.annotations.find(a => a.comment === '极限与路径无关').color, 'blue');
  // 4. reading place: scroll to page 6, reload, come back there; marks and the thread survive
  await p.locator('#scroller').evaluate(sc => { sc.scrollTop = sc.querySelector('.dpage[data-page="6"]').offsetTop + 20; });
  await p.waitForTimeout(2200);
  await p.reload({waitUntil: 'networkidle'}); await p.waitForTimeout(1500);
  const where = await p.evaluate(() => document.getElementById('scroller').scrollTop), six = await p.evaluate(() => document.querySelector('#scroller .dpage[data-page="6"]').offsetTop);
  assert.ok(Math.abs(where - six) < 40, 'the reading place comes back'); assert.equal((await state()).page, 6);
  await p.locator('#scroller').evaluate(sc => { sc.scrollTop = 0; }); await p.waitForTimeout(800);
  assert.equal(await p.locator('.yn[data-page="1"]').count(), 2); assert.equal(await p.locator('#src .dpage[data-page="1"] .hl').count(), 2);
  await p.locator('.yn.q .peekans').first().click(); await p.waitForTimeout(500);
  assert.equal(await p.locator('.yn.open .atext').count(), 2, 'the question keeps its conversation');
  await p.locator('.yn:not(.q)', {hasText: '极限与路径无关'}).hover(); await p.locator('.yn:not(.q)', {hasText: '极限与路径无关'}).locator('[data-unmark]').click();
  await p.waitForTimeout(600); st = await state(); assert.equal(st.annotations.length, 1);
  await p.screenshot({path: out + '/after.png'});
  const pending = () => p.evaluate(() => Object.keys(localStorage).filter(k => k.startsWith('knotera.ask.pending.')).map(k => JSON.parse(localStorage.getItem(k))));
  const countBefore = (await api('/api/memory/ask/history?doc_id=' + docId)).items.length;
  await p.locator('#dockInput').fill('取消测试'); await p.locator('#dockInput').press('Enter');
  await p.waitForFunction(() => [...document.querySelectorAll('[data-stop-ask]')].some(b => !b.disabled));
  const cancelledTask = (await pending())[0].id;
  await p.locator('[data-stop-ask]:enabled').click();
  await p.waitForFunction(() => !document.querySelector('.atext.writing'));
  assert.equal((await api('/api/memory/ask/tasks/' + cancelledTask)).status, 'cancelled');
  assert.equal((await api('/api/memory/ask/history?doc_id=' + docId)).items.length, countBefore);
  await p.locator('#dockInput').fill('恢复测试'); await p.locator('#dockInput').press('Enter');
  await p.waitForFunction(() => Object.keys(localStorage).some(k => k.startsWith('knotera.ask.pending.')));
  const resumedTask = (await pending())[0].id;
  await p.reload({waitUntil: 'networkidle'});
  await p.waitForFunction(() => !Object.keys(localStorage).some(k => k.startsWith('knotera.ask.pending.')) && !document.querySelector('.atext.writing'), null, {timeout:30000});
  assert.equal((await api('/api/memory/ask/tasks/' + resumedTask)).status, 'completed');
  assert.equal((await api('/api/memory/ask/history?doc_id=' + docId)).items.length, countBefore + 1);
  assert.equal(await p.locator('.qhead', {hasText:'恢复测试'}).count(), 1);
  await p.screenshot({path:out+'/resumed.png'});
  console.log('harness check: existing reading flows, cancel, resume without duplicate; errors', errs.length, errs.join(' | '));
  assert.deepEqual(errs, []);
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
