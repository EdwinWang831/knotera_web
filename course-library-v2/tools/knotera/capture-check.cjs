// knotera capturing articles: a web article from the shelf's header into 待整理, through its card (an article needs no
// recognition) to a subject; a PDF link straight into a subject from its page; a link dropped on a lantern; the same
// address again; a page with no article; the bookmarklet's #capture= address; the material's original page and search by
// author; and the header form at phone width. Run against tools/local_server.py, whose pretend site on the next port
// serves the pages (temporary data, simulated model); it captures and files, so never point it at a live server.
//   python tools/local_server.py --data /tmp/knotera-check &
//   KNOTERA_BASE=http://127.0.0.1:8797 node tools/knotera/capture-check.cjs      (WEBKIT=1 for WebKit)
const {chromium, webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict'), fs = require('fs'), path = require('path');
const base = process.env.KNOTERA_BASE || 'http://127.0.0.1:8797', out = process.env.ARTIFACT_DIR || require('os').tmpdir() + '/knotera-capture';
const site = base.replace(/:(\d+)$/, (_, p) => ':' + (+p + 1));
fs.mkdirSync(out, {recursive: true});
if (!/^http:\/\/(127\.0\.0\.1|localhost)(:|\/|$)/.test(base)) throw new Error('only for a local check server');
(async () => {
  const b = await (process.env.WEBKIT ? webkit.launch() : chromium.launch(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {}));
  const p = await (await b.newContext({viewport: {width: 1380, height: 820}})).newPage(), errs = [];
  p.on('pageerror', e => errs.push('pageerror ' + e.message));
  const api = async u => (await p.request.get(base + u)).json();
  const material = async title => (await api('/api/library')).subjects.flatMap(s => s.materials.map(m => ({...m, subject: s.name}))).find(m => m.title === title);
  const card = p.locator('#work .wcard'), subj = p.locator('#subj'), up = p.locator('#upcard');
  const lantern = async name => { await p.locator('.sring[data-sub]', {hasText: name}).evaluate(el => el.click()); await subj.locator('h2', {hasText: name}).waitFor(); };
  const back = async () => { if (await subj.isVisible()) await subj.locator('[data-hback]').click(); await p.waitForTimeout(400); };
  await p.goto(base + '/course-library-v2/knotera.html#home', {waitUntil: 'networkidle'}); await p.locator('.sring[data-sub]').first().waitFor(); await p.waitForTimeout(1200);

  // 1. A web article from the header: 待整理, its card says no recognition is needed, filed as 论文与文章 under its own title.
  await p.locator('[data-capture]').click();
  await p.locator('[data-captureform] input').fill(site + '/robots.html'); await p.locator('[data-captureform] input').press('Enter');
  assert.match(await up.locator('header b').textContent(), /收藏/);
  await card.locator('#wopts').waitFor({timeout: 30000});
  assert.match(await card.textContent(), /收藏自 Example Review：文字直接取自网页，不需要识别/);
  assert.match(await up.textContent(), /「What work can robots do\?」已进待整理/);
  assert.match(await card.textContent(), /看起来是论文与文章/);
  assert.deepEqual([await card.locator('[name=qwen_proofread]').isChecked(), await card.locator('[name=make_latex]').isChecked()], [false, false]);
  assert.equal(await card.locator('[name=mathpix_mode]:checked').getAttribute('value'), 'off');
  await p.screenshot({path: path.join(out, 'card.png')});
  await card.locator('[data-wstart]').click(); await card.locator('#wfile').waitFor({timeout: 30000});
  assert.equal(await card.locator('[name=title]').inputValue(), 'What work can robots do?');
  assert.equal(await card.locator('[name=category]').inputValue(), 'article');
  await card.locator('[name=subject_name]').fill('好文章'); await card.locator('[data-wconfirm]').click();
  await card.locator('[data-wread]').waitFor({timeout: 20000});
  const article = await material('What work can robots do?');
  assert.ok(article && article.subject === '好文章' && article.category === 'article' && article.organization?.result?.knowledge_points?.length);
  await card.locator('[data-wread]').click();
  await p.waitForFunction(() => !document.body.classList.contains('home-on') && document.getElementById('subject').textContent.includes('What work can robots do?'), null, {timeout: 20000});
  await p.waitForFunction(() => { const i = document.querySelector('#src .dpage[data-page="1"] img'); return i && i.complete && i.naturalWidth > 0; }, null, {timeout: 20000});
  await p.screenshot({path: path.join(out, 'reading.png')});

  // 2. A PDF link from a subject's page, straight in; its tools open the original and say where it came from.
  await p.locator('#shelfBtn').click(); await p.locator('.sring[data-sub]').first().waitFor(); await p.waitForTimeout(1200);
  await lantern('好文章');
  await subj.locator('[data-capturein] input').fill(site + '/paper.pdf'); await subj.locator('[data-capturein] input').press('Enter');
  await up.locator('.up.done', {hasText: '已放进「好文章」'}).waitFor({timeout: 30000});
  assert.match(await up.textContent(), /「Exposure of Work to Robots」已放进「好文章」/);
  const row = subj.locator('.mlist li:not(.medit)', {hasText: 'Exposure of Work to Robots'}); await row.waitFor();
  assert.match(await row.textContent(), /文章 · 127\.0\.0\.1 · 2 页/);
  await row.locator('[data-mmore]').click();
  assert.equal(await subj.locator('.medit .msrc').getAttribute('href'), site + '/paper.pdf');
  assert.match(await subj.locator('.medit .mfrom').textContent(), /127\.0\.0\.1/);
  assert.equal(await subj.locator('.medit [data-mcat="article"]').getAttribute('aria-pressed'), 'true');

  // 3. The same article again: nothing fetched twice; dropped as a link onto a lantern it goes into that subject.
  await back();
  await p.locator('.sring[data-sub]', {hasText: '分析课程'}).locator('.rbox').evaluate((el, url) => {
    const t = new DataTransfer(); t.setData('text/uri-list', url);
    for (const type of ['dragover', 'drop']) { const e = new Event(type, {bubbles: true, cancelable: true}); Object.defineProperty(e, 'dataTransfer', {value: t}); el.dispatchEvent(e); }
  }, site + '/robots.html');
  await up.locator('.up.done', {hasText: '之前收藏过，已放进「分析课程」'}).waitFor({timeout: 30000});
  const twice = (await api('/api/library')).subjects.filter(s => s.materials.some(m => m.title.startsWith('What work can robots do')));
  assert.deepEqual(twice.map(s => s.name).sort(), ['分析课程', '好文章']);

  // 4. A page with no article in it says why, and nothing is filed.
  await p.locator('[data-capture]').click();
  await p.locator('[data-captureform] input').fill(site + '/empty.html'); await p.locator('[data-captureform] input').press('Enter');
  await up.locator('.up.fail').waitFor({timeout: 30000});
  assert.match(await up.locator('.up.fail').textContent(), /没能从这个网页里取出正文/);

  // 5. Search finds a captured article by its author.
  await p.keyboard.press('/'); await p.locator('#findq').fill('Massenkoff');
  await p.locator('#fres section', {hasText: '资料'}).waitFor();
  assert.match(await p.locator('#fres section', {hasText: '资料'}).textContent(), /What work can robots do\?/);
  await p.keyboard.press('Escape');

  // 6. The bookmarklet: knotera opened at #capture=<address> captures it into 待整理.
  await p.locator('#meBtn').click();
  assert.match(await p.locator('#bookmarklet').getAttribute('href'), /^javascript:void\(open\('http:\/\/127\.0\.0\.1:\d+\/course-library-v2\/knotera\.html#capture='/);
  await p.keyboard.press('Escape');
  // the bookmark opens knotera in a new tab
  const tab = await p.context().newPage(); tab.on('pageerror', e => errs.push('pageerror ' + e.message));
  await tab.goto(base + '/course-library-v2/knotera.html#capture=' + encodeURIComponent(site + '/paper.pdf'), {waitUntil: 'networkidle'});
  await tab.locator('#work .wcard #wopts').waitFor({timeout: 30000});
  assert.match(await tab.locator('#work .wcard').textContent(), /Exposure of Work to Robots/);
  assert.equal(new URL(tab.url()).hash, '#home');
  await tab.close();

  // 7. The failure stays until it is put away; then the header's form at phone width.
  await up.locator('[data-upclose]').click(); assert.equal(await up.isHidden(), true);
  await p.setViewportSize({width: 390, height: 844}); await p.waitForTimeout(600);
  await p.locator('[data-capture]').click(); await p.locator('[data-captureform] input').waitFor();
  assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'no horizontal overflow');
  await p.screenshot({path: path.join(out, 'phone-form.png')});

  console.log(`capture check (${process.env.WEBKIT ? 'webkit' : 'chromium'}): article to 待整理 and a subject, PDF link, again, link drop, no article, search by author, bookmarklet, phone; errors`, errs.length, errs.join(' | '));
  assert.deepEqual(errs, []);
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
