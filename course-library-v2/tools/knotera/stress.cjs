// node tools/stress.cjs — rapid input: view switching, fold spam, step across page boundaries, scroll turns; reports stuck states and errors.
const fs = require('fs'), path = require('path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {cachedFont} = require('./fonts.cjs');
const DIR = path.join(__dirname, '..', '..'), OUTROOT = process.env.ARTIFACT_DIR || path.join(require('os').tmpdir(), 'knotera-check'), OUT = path.join(OUTROOT, 'check'); fs.mkdirSync(OUT, {recursive: true});
const TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.mjs': 'text/javascript', '.png': 'image/png', '.woff2': 'font/woff2'};
(async () => {
  const b = await chromium.launch({...(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {})});
  const vp = {width: 1380, height: 620};
  const ctx = await b.newContext({viewport: vp});
  await ctx.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, async r => { const u = r.request().url(); try { return r.fulfill({path: cachedFont(u), contentType: u.includes('googleapis') ? 'text/css' : 'font/woff2', headers: {'access-control-allow-origin': '*'}}); } catch { return r.abort(); } });
  await ctx.route('http://duo.test/**', r => {
    const p = decodeURIComponent(new URL(r.request().url()).pathname).slice(1) || 'knotera.html', f = path.join(DIR, p);
    return fs.existsSync(f) ? r.fulfill({path: f, contentType: TYPES[path.extname(f)] || 'application/octet-stream'}) : r.fulfill({status: 404});
  });
  const pg = await ctx.newPage(); let errors = 0;
  pg.on('pageerror', e => { errors++; console.log('pageerror', e.message); }); pg.on('console', m => m.type() === 'error' && (errors++, console.log('console', m.text())));
  await pg.goto('http://duo.test/knotera.html'); await pg.waitForTimeout(1500);
  const state = () => pg.evaluate(() => ({fold: document.getElementById('foldLabel').textContent, viewing: document.body.classList.contains('viewing'), focus: !document.getElementById('focus').hidden, roots: document.getElementById('focus').children.length, page: document.querySelector('#vpos')?.textContent, device: document.getElementById('device').style.visibility, view: document.querySelector('[data-view][aria-checked=true]')?.dataset.view}));
  // rapid view switching while folding
  for (const k of ['1', '2', '3', '4', '5', '2', '3', '1']) { await pg.keyboard.press(k); await pg.waitForTimeout(90); }
  await pg.waitForTimeout(2500); console.log('after rapid switching', JSON.stringify(await state()));
  // fold spam
  for (let i = 0; i < 7; i++) { await pg.keyboard.press('\\'); await pg.waitForTimeout(140); }
  await pg.waitForTimeout(3000); console.log('after fold spam', JSON.stringify(await state()));
  // make sure we are folded in step view, then walk down across page boundaries
  await pg.keyboard.press('3'); await pg.waitForTimeout(2600); console.log('step', JSON.stringify(await state()));
  for (let i = 0; i < 7; i++) { await pg.keyboard.press('ArrowDown'); await pg.waitForTimeout(560); }
  console.log('after 7 steps down', JSON.stringify(await state()));
  await pg.screenshot({path: path.join(OUT, 'stress-step.png')});
  for (let i = 0; i < 3; i++) { await pg.keyboard.press('ArrowUp'); await pg.waitForTimeout(560); }
  console.log('after 3 up', JSON.stringify(await state()));
  // scroll view turns
  await pg.keyboard.press('2'); await pg.waitForTimeout(1600);
  for (let i = 0; i < 3; i++) { await pg.keyboard.press('ArrowLeft'); await pg.waitForTimeout(700); }
  console.log('scroll after 3 left', JSON.stringify(await state()));
  await pg.screenshot({path: path.join(OUT, 'stress-scroll.png')});
  await pg.keyboard.press('\\'); await pg.waitForTimeout(2200);
  await pg.waitForTimeout(1500); console.log('settled', JSON.stringify(await state()));
  console.log('unfolded', JSON.stringify(await state()), 'errors', errors);
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
