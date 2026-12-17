// knotera drawing pictures by itself: a question the decision model judges a picture would help gets one under its
// answer, in a sandboxed frame the reader can use; enlarged; a question that would not gets none; a picture that does
// not run is corrected once by itself; after a reload an opened conversation shows its picture again; the theme
// follows. Run against tools/local_server.py, whose simulated decision model wants a picture for 一致收敛 and 画
// and whose simulated writer returns a broken program first for 坏图; it writes, so never point it at a live server.
//   python tools/local_server.py --data /tmp/knotera-check &
//   KNOTERA_BASE=http://127.0.0.1:8797 node tools/knotera/visual-check.cjs      (WEBKIT=1 for WebKit)
const {chromium, webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict'), fs = require('fs'), path = require('path');
const base = process.env.KNOTERA_BASE || 'http://127.0.0.1:8797', out = process.env.ARTIFACT_DIR || require('os').tmpdir() + '/knotera-visual';
fs.mkdirSync(out, {recursive: true});
if (!/^http:\/\/(127\.0\.0\.1|localhost)(:|\/|$)/.test(base)) throw new Error('only for a local check server');
(async () => {
  const b = await (process.env.WEBKIT ? webkit.launch() : chromium.launch(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {}));
  const p = await (await b.newContext({viewport: {width: 1380, height: 860}})).newPage(), errs = [];
  p.on('pageerror', e => errs.push('pageerror ' + e.message));
  const api = async u => (await p.request.get(base + u)).json();
  const askPage = async q => {
    await p.locator('#dockInput').fill(q); await p.locator('#dockInput').press('Enter');
    await p.waitForFunction(q => { const card = [...document.querySelectorAll('.yn.open')].find(c => c.textContent.includes(q));
      return card && !card.querySelector('.atext.writing') && card.querySelector('.atext')?.textContent.includes('第三步'); }, q, {timeout: 30000});
    return p.locator('.yn.open', {hasText: q});
  };
  const frameOf = async card => (await card.locator('.viz iframe').elementHandle()).contentFrame();
  const askId = async q => (await api('/api/studia/bootstrap')).asks.find(a => a.question === q).id;
  await p.goto(base + '/course-library-v2/knotera.html', {waitUntil: 'networkidle'}); await p.waitForTimeout(1500);

  // 1. A question about uniform convergence: the answer first, the picture under it by itself, in a sandbox
  const q1 = '这里的一致收敛怎么理解？', card = await askPage(q1);
  await card.locator('.viz iframe').waitFor({timeout: 20000});
  assert.match(await card.locator('.viz .vizhead').textContent(), /的一致收敛/);
  assert.match(await card.locator('.viz .vizcap').textContent(), /拖动/);
  assert.equal(await card.locator('.viz iframe').getAttribute('sandbox'), 'allow-scripts');
  const f1 = await frameOf(card);
  await f1.locator('.kv-view svg polyline').first().waitFor();
  const before = await f1.locator('.kv-note').textContent();
  await f1.locator('input[type=range]').evaluate(el => { el.value = 30; el.dispatchEvent(new Event('input', {bubbles: true})); });
  await p.waitForTimeout(200);
  assert.notEqual(await f1.locator('.kv-note').textContent(), before, 'the slider redraws it');
  // the frame reports its picture's height once drawn, asynchronously
  await p.waitForFunction(q => [...document.querySelectorAll('.yn.open')].find(c => c.textContent.includes(q))?.querySelector('.viz iframe')?.getBoundingClientRect().height > 200, q1, {timeout: 10000});
  assert.equal((await api(`/api/memory/asks/${await askId(q1)}/visual`)).status, 'ready');
  await p.screenshot({path: path.join(out, 'answer-with-picture.png')});

  // 2. Enlarged, and closed with Esc
  await card.locator('[data-vizbig]').click();
  await p.locator('#vizbig iframe').waitFor();
  assert.ok((await p.locator('#vizbig iframe').boundingBox()).width > 700, 'larger than in the card');
  await p.screenshot({path: path.join(out, 'enlarged.png')});
  await p.keyboard.press('Escape'); assert.equal(await p.locator('#vizbig').count(), 0);

  // 3. A question that a picture would not help: no picture
  const plain = await askPage('这个记号是什么意思？');
  await p.waitForTimeout(1500);
  assert.equal(await plain.locator('.viz').count(), 0);
  assert.equal((await p.request.get(`${base}/api/memory/asks/${await askId('这个记号是什么意思？')}/visual`)).status(), 404);

  // 4. A picture that does not run: rewritten once by itself, and the corrected one shown
  const expected = errs.length;   // the broken program's own SyntaxError may surface as a page error: meant
  const broken = await askPage('画一张坏图');
  await p.waitForFunction(() => [...document.querySelectorAll('.yn.open .viz .vizhead')].some(h => h.textContent.includes('改正后的')), null, {timeout: 30000});
  const fixed = await api(`/api/memory/asks/${await askId('画一张坏图')}/visual`);
  assert.deepEqual([fixed.status, fixed.repairs, fixed.can_repair], ['ready', 1, false]);
  await (await frameOf(broken)).locator('.kv-view svg polyline').first().waitFor();
  errs.length = expected;

  // 5. After a reload the first conversation shows its picture again when opened
  await p.reload({waitUntil: 'networkidle'}); await p.waitForTimeout(1500);
  const again = p.locator('.yn.q', {hasText: q1});
  await again.locator('.peekans, .qhead').first().click();
  await p.locator('.yn.open .viz iframe').waitFor({timeout: 15000});
  await (await frameOf(p.locator('.yn.open'))).locator('.kv-view svg polyline').first().waitFor();

  // 6. The theme follows knotera's switch
  await p.evaluate(() => document.getElementById('theme').click()); await p.waitForTimeout(300);
  const dark = await p.evaluate(() => document.documentElement.dataset.theme);
  const paper = await (await frameOf(p.locator('.yn.open'))).evaluate(() => getComputedStyle(document.getElementById('root')).getPropertyValue('--paper').trim());
  assert.equal(paper, dark === 'dark' ? '#211f1c' : '#fbfaf7');
  await p.screenshot({path: path.join(out, 'theme.png')});

  console.log(`visual check (${process.env.WEBKIT ? 'webkit' : 'chromium'}): picture under the answer, slider, enlarged, none when not wanted, corrected once, after reload, theme; errors`, errs.length, errs.join(' | '));
  assert.deepEqual(errs, []);
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
