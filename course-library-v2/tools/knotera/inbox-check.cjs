// knotera uploads and 待整理 on the real library: drops onto a lantern and into 待整理, a card that could not be read,
// filing without processing into a new subject, a Qwen-proofread file through review (filters, one page, the rest at
// once) to filing and reading, a large upload that survives a dropped connection, one that continues after a reload, and
// the card at phone width. Run against tools/local_server.py (temporary data, simulated model); it uploads and
// files, so never point it at a live server.
//   python tools/local_server.py --data /tmp/knotera-check &
//   KNOTERA_BASE=http://127.0.0.1:8797 FIXTURE_DIR=/tmp/knotera-check/fixtures node tools/knotera/inbox-check.cjs      (WEBKIT=1 for WebKit)
const {chromium, webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict'), fs = require('fs'), path = require('path');
const base = process.env.KNOTERA_BASE || 'http://127.0.0.1:8797', fixtures = process.env.FIXTURE_DIR;
const out = process.env.ARTIFACT_DIR || require('os').tmpdir() + '/knotera-inbox';
fs.mkdirSync(out, {recursive: true});
if (!fixtures) throw new Error('FIXTURE_DIR is required');
if (!/^http:\/\/(127\.0\.0\.1|localhost)(:|\/|$)/.test(base)) throw new Error('only for a local check server');
(async () => {
  const b = await (process.env.WEBKIT ? webkit.launch() : chromium.launch(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {}));
  const p = await (await b.newContext({viewport: {width: 1380, height: 820}})).newPage(), errs = [];
  // WebKit sometimes reports a piece this check cuts off as a page error, although the page catches it and retries
  p.on('pageerror', e => /\/api\/uploads\/\w+\?offset=\d+ due to access control checks/.test(e.message) || errs.push('pageerror ' + e.message));
  const api = async u => (await p.request.get(base + u)).json();
  const subjects = async () => (await api('/api/library')).subjects;
  // a file dropped onto an element, as the browser hands it over (with a fixed modified time, as a file on disk has). The page
  // fetches the bytes from a route first, then drops them in one go, so the lanterns cannot be redrawn in between.
  await p.route('**/__fixture/*', r => r.fulfill({body: fs.readFileSync(path.join(fixtures, decodeURIComponent(r.request().url().split('/').pop()))), contentType: 'application/pdf'}));
  const drop = async (sel, names) => {
    await p.evaluate(async names => { window.__drop = []; for (const n of names) window.__drop.push(new File([await (await fetch('/__fixture/' + encodeURIComponent(n))).blob()], n, {type: 'application/pdf', lastModified: 1700000000000})); }, names);
    await p.locator(sel).first().evaluate(el => {
      const t = new DataTransfer(); for (const f of window.__drop) t.items.add(f);
      for (const type of ['dragover', 'drop']) { const e = new Event(type, {bubbles: true, cancelable: true}); Object.defineProperty(e, 'dataTransfer', {value: t}); el.dispatchEvent(e); }
    });
  };
  const card = p.locator('#work .wcard');
  await p.goto(base + '/course-library-v2/knotera.html#home', {waitUntil: 'networkidle'});
  await p.locator('.sring[data-sub]').first().waitFor(); await p.waitForTimeout(1200);

  // 1. Onto a lantern: straight into that subject.
  const first = (await subjects())[0];
  await drop(`.sring[data-sub="s${first.id.slice(0, 8)}"] .rbox`, ['第三讲.pdf']);
  await p.locator('#upcard .up.done').waitFor({timeout: 20000});
  assert.match(await p.locator('#upcard').textContent(), /已放进「分析课程」/);
  assert.ok((await subjects())[0].materials.some(m => m.title === '第三讲'));

  // 2. Two files onto the shelf itself: both into 待整理, listed there.
  await drop('#rings', ['习题课一.pdf', '习题课二.pdf']);
  await p.waitForFunction(() => document.querySelectorAll('#upcard .up.done').length === 2, null, {timeout: 20000});
  await p.waitForTimeout(600); assert.equal(await card.count(), 0, 'several files do not open a card');
  // lanterns drift, so they are never still enough for a pointer click
  await p.locator('.sring.inbox').evaluate(el => el.click()); await p.locator('.mrow[data-work]').first().waitFor();
  assert.equal(await p.locator('.mrow[data-work]').count(), 2);

  // 3. 不识别，直接归档 into a new subject.
  // the first read fails: the card says why, and 重试 reads it again
  await p.route('**/api/library/inbox/*', r => r.fulfill({status: 503, json: {detail: '服务器暂时不可用。'}}), {times: 1});
  await p.locator('.mrow[data-work]', {hasText: '习题课一'}).click();
  await card.locator('.wmsg', {hasText: '服务器暂时不可用。'}).waitFor();
  await card.locator('[data-wreload]').click();
  await card.locator('#wopts').waitFor();
  await card.locator('[data-wskip]').click(); await card.locator('#wfile').waitFor();
  assert.equal(await card.locator('[name=title]').inputValue(), '习题课一');
  await card.locator('[name=subject_name]').fill('复习资料');
  assert.equal(await card.locator('#wsubhint').textContent(), '归档时新建这个科目');
  await card.locator('[data-wconfirm]').click();
  await card.locator('[data-wread]').waitFor({timeout: 20000});
  assert.match(await card.locator('.wnote').textContent(), /已归入「复习资料」/);
  await card.locator('[data-wclose]').first().click();
  await p.locator('.sring[data-sub]', {hasText: '复习资料'}).waitFor();

  // 4. Into 待整理 with Qwen: options preset by kind, review, filing, reading.
  await p.locator('[data-hback]').click().catch(() => {});
  await drop('.sring.inbox .rbox', ['三页讲义.pdf']);
  await card.locator('#wopts').waitFor({timeout: 20000});
  assert.match(await card.locator('.wsub').first().textContent(), /看起来是课件/);
  assert.equal(await card.locator('[name=qwen_proofread]').isChecked(), true);
  assert.equal(await card.locator('[name=make_latex]').isChecked(), false, 'slides start without a LaTeX edition');
  await card.locator('[data-wstart]').click();
  await card.locator('.wfilter').waitFor({timeout: 30000});
  const count = k => card.locator(`[data-wfilter="${k}"] span`).textContent();
  assert.equal(await count('waiting'), '3'); assert.equal(await count('doubt'), '2');
  assert.ok(await card.locator('[data-wfinish]').isDisabled(), 'finishing waits for every page');
  await card.locator('[data-wfilter="doubt"]').click(); assert.equal(await card.locator('.wpage').count(), 2);
  await p.waitForFunction(() => { const i = document.querySelector('#work .wpage img'); return i && i.complete && i.naturalWidth > 0; }, null, {timeout: 20000});
  await p.screenshot({path: path.join(out, 'review.png')});
  await card.locator('.wpage', {hasText: '第 3 页'}).locator('[data-wdecision="accept"]').click();
  await p.waitForFunction(() => document.querySelector('#work [data-wfilter="waiting"] span')?.textContent === '2');
  await card.locator('[data-wall="accept"]').click();
  await card.locator('.wmsg', {hasText: '已处理 2 页。'}).waitFor();
  await card.locator('[data-wfinish]:not([disabled])').click();
  await card.locator('#wfile').waitFor({timeout: 30000});
  assert.equal(await card.locator('[name=subject_name]').inputValue(), '分析课程');
  assert.equal(await card.locator('#wsubhint').textContent(), '归入已有科目');
  await card.locator('[name=title]').fill('三页讲义整理版');
  await p.screenshot({path: path.join(out, 'filing.png')});
  await card.locator('[data-wconfirm]').click(); await card.locator('[data-wread]').waitFor({timeout: 20000});
  const filed = (await subjects())[0].materials.find(m => m.title === '三页讲义整理版');
  assert.ok(filed && filed.organization.result.knowledge_points.length, 'filed with its knowledge points');
  await card.locator('[data-wread]').click();
  await p.waitForFunction(() => !document.body.classList.contains('home-on') && document.getElementById('subject').textContent.includes('三页讲义整理版'), null, {timeout: 20000});

  // 5. A large file: a dropped connection is retried, the progress shows, then its card opens.
  let puts = 0, cut = true;
  await p.route('**/api/uploads/*?offset=*', r => { puts++; if (cut) { cut = false; return r.abort('internetdisconnected'); } return r.continue(); });
  await p.locator('#shelfBtn').click(); await p.locator('.sring.inbox').waitFor(); await p.waitForTimeout(800);
  await p.evaluate(() => { window.__notes = []; new MutationObserver(() => { const t = document.getElementById('upcard')?.textContent; if (t && window.__notes.at(-1) !== t) window.__notes.push(t); }).observe(document.body, {subtree: true, childList: true, characterData: true}); });
  await drop('.sring.inbox .rbox', ['大文件.pdf']);
  await card.locator('#wopts').waitFor({timeout: 60000});
  const notes = await p.evaluate(() => window.__notes);
  assert.ok(notes.some(t => /网络中断，1 秒后重试/.test(t)), 'a dropped piece is retried');
  assert.ok(notes.some(t => /大文件\.pdf\d+%/.test(t)), 'progress is shown');
  assert.equal(puts, 3, 'two pieces, one of them sent twice');
  await p.unroute('**/api/uploads/*?offset=*');

  // 6. Cut off for good and the page reloaded: dropping the same file again continues from the piece already sent.
  // closing refreshes the shelf and redraws its lanterns; drop once that is done
  await card.locator('[data-wclose]').first().click(); await p.waitForLoadState('networkidle'); await p.waitForTimeout(300);
  cut = true; puts = 0;
  await p.route('**/api/uploads/*?offset=*', r => ++puts > 1 && cut ? r.abort('internetdisconnected') : r.continue());
  await drop('.sring.inbox .rbox', ['大文件续传.pdf']);
  await p.locator('#upcard', {hasText: '网络中断'}).waitFor({timeout: 30000});
  await drop('.sring.inbox .rbox', ['大文件续传.pdf']);   // dropped again while it is still going: not queued twice
  assert.equal(await p.locator('#ktoast').textContent(), '「大文件续传.pdf」正在上传。');
  assert.equal(await p.locator('#upcard .up').count(), 1);
  // the connection stays down until the page is gone, so the retries cannot finish it first
  await p.reload({waitUntil: 'networkidle'});
  if (!await p.locator('#home:not([hidden]) .sring.inbox').count()) await p.locator('#shelfBtn').click();
  await p.locator('.sring.inbox').waitFor(); await p.waitForTimeout(1200);
  const offsets = [];
  await p.unroute('**/api/uploads/*?offset=*');
  await p.route('**/api/uploads/*?offset=*', r => { offsets.push(+new URL(r.request().url()).searchParams.get('offset')); return r.continue(); });
  await p.evaluate(() => { window.__notes = []; new MutationObserver(() => { const t = document.getElementById('upcard')?.textContent; if (t && window.__notes.at(-1) !== t) window.__notes.push(t); }).observe(document.body, {subtree: true, childList: true, characterData: true}); });
  await drop('.sring.inbox .rbox', ['大文件续传.pdf']);
  await card.locator('#wopts').waitFor({timeout: 60000});
  const resumed = await p.evaluate(() => window.__notes);
  assert.ok(resumed.some(t => /从 66% 处继续/.test(t)), 'the upload continues where it stopped: ' + resumed.join(' / '));
  // the remaining piece only (a reply lost on the way is sent again, and the server says it already has it)
  assert.ok(offsets.length && offsets.every(o => o === 8 * 1024 * 1024), 'only the remaining piece is sent: ' + offsets);
  assert.equal(await p.evaluate(() => localStorage.getItem('knotera.uploads')), '{}', 'a finished upload is forgotten');
  await p.unroute('**/api/uploads/*?offset=*');

  // 7. The card at phone width.
  await p.setViewportSize({width: 390, height: 844}); await p.waitForTimeout(400);
  assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'no horizontal overflow');
  await p.screenshot({path: path.join(out, 'card-phone.png')});
  console.log(`inbox check (${process.env.WEBKIT ? 'webkit' : 'chromium'}): lantern drop, shelf drop, failed read, file without processing, review, filing, reading, large upload, resume after reload; errors`, errs.length, errs.join(' | '));
  assert.deepEqual(errs, []);
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
