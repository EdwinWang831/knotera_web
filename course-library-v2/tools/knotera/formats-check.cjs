// knotera taking files that are not PDF: a Word document and a phone photo dropped on the shelf go into 待整理 as PDFs (the
// server converts them; a Word document needs LibreOffice there, and without it the card says so), a zip is skipped and
// said to be; a Word document dropped on a lantern goes straight into that subject; the pickers take these files too.
// Run against tools/local_server.py, which writes the files; it uploads, so never point it at a live server.
//   python tools/local_server.py --data /tmp/knotera-check &
//   KNOTERA_BASE=http://127.0.0.1:8797 FIXTURE_DIR=/tmp/knotera-check/fixtures node tools/knotera/formats-check.cjs      (WEBKIT=1 for WebKit)
const {chromium, webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict'), fs = require('fs'), path = require('path');
const base = process.env.KNOTERA_BASE || 'http://127.0.0.1:8797', fixtures = process.env.FIXTURE_DIR;
const out = process.env.ARTIFACT_DIR || require('os').tmpdir() + '/knotera-formats';
fs.mkdirSync(out, {recursive: true});
if (!fixtures) throw new Error('FIXTURE_DIR is required');
if (!/^http:\/\/(127\.0\.0\.1|localhost)(:|\/|$)/.test(base)) throw new Error('only for a local check server');
const TYPES = {'.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', '.jpg': 'image/jpeg', '.zip': 'application/zip'};
(async () => {
  const b = await (process.env.WEBKIT ? webkit.launch() : chromium.launch(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {}));
  const p = await (await b.newContext({viewport: {width: 1380, height: 820}})).newPage(), errs = [];
  p.on('pageerror', e => errs.push('pageerror ' + e.message));
  const api = async u => (await p.request.get(base + u)).json();
  await p.route('**/__fixture/*', r => r.fulfill({body: fs.readFileSync(path.join(fixtures, decodeURIComponent(r.request().url().split('/').pop())))}));
  // files dropped onto an element as the browser hands them over, each with its own type
  const drop = async (sel, names) => {
    await p.evaluate(async ([names, types]) => { window.__drop = []; for (const n of names) window.__drop.push(new File([await (await fetch('/__fixture/' + encodeURIComponent(n))).blob()], n, {type: types[n.slice(n.lastIndexOf('.'))] || '', lastModified: 1700000000000})); }, [names, TYPES]);
    await p.locator(sel).first().evaluate(el => {
      const t = new DataTransfer(); for (const f of window.__drop) t.items.add(f);
      for (const type of ['dragover', 'drop']) { const e = new Event(type, {bubbles: true, cancelable: true}); Object.defineProperty(e, 'dataTransfer', {value: t}); el.dispatchEvent(e); }
    });
  };
  await p.goto(base + '/course-library-v2/knotera.html#home', {waitUntil: 'networkidle'});
  await p.locator('.sring[data-sub]').first().waitFor(); await p.waitForTimeout(1200);

  // 1. The picker takes Office documents and photos
  assert.match(await p.locator('#pdfFile').getAttribute('accept'), /\.pptx.*\.docx.*\.jpg/);

  // 2. A Word document, a photo and a zip onto the shelf: the zip is skipped and said to be; the others go into 待整理
  await drop('#rings', ['讲义.docx', '黑板照片.jpg', 'notes.zip']);
  await p.locator('#ktoast:not([hidden])', {hasText: '1 个不是 PDF、PPT、Word、Excel 或图片，已跳过'}).waitFor();
  await p.waitForFunction(() => document.querySelectorAll('#upcard .up.done, #upcard .up.fail').length === 2, null, {timeout: 60000});
  const inbox = (await api('/api/library/inbox')).items;
  const photo = inbox.find(i => i.filename === '黑板照片.pdf');
  assert.ok(photo && photo.page_count === 1, 'the photo is a one-page PDF');
  const word = inbox.find(i => i.filename === '讲义.pdf'), office = !!word;
  if (!office) assert.match(await p.locator('#upcard .up.fail').textContent(), /LibreOffice/, 'without LibreOffice the card says so');
  await p.screenshot({path: path.join(out, 'shelf.png')});

  // 3. 待整理 lists them by their names, and its button says it takes files
  await p.locator('.sring[data-sub]', {hasText: '待整理'}).evaluate(el => el.click());
  await p.locator('#subj [data-putpdf="in"]', {hasText: '上传文件'}).waitFor();
  assert.match(await p.locator('#subj').textContent(), /黑板照片/);
  if (office) assert.match(await p.locator('#subj').textContent(), /讲义/);
  await p.locator('#subj [data-hback]').click(); await p.waitForTimeout(500);

  // 4. A Word document onto a lantern: straight into that subject, named without its extension
  if (office) {
    await drop('.sring[data-sub]:not(.inbox) .rbox', ['第五讲.docx']);
    await p.locator('#upcard .up.done', {hasText: '已放进'}).waitFor({timeout: 60000});
    const filed = (await api('/api/library')).subjects.flatMap(s => s.materials).find(m => m.title === '第五讲');
    assert.ok(filed && filed.page_count >= 1, 'a Word document filed as a material');
  }

  console.log(`formats check (${process.env.WEBKIT ? 'webkit' : 'chromium'}): picker, photo, ${office ? 'Word into 待整理 and a subject' : 'Word refused without LibreOffice'}, zip skipped; errors`, errs.length, errs.join(' | '));
  assert.deepEqual(errs, []);
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
