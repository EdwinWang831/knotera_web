// node tools/knotera/viz-check.cjs — the visualisation kit and its sandbox, on the sample gallery
// (assets/knotera/viz/gallery.html): every sample runs without an error and answers its controls (a slider, a choice,
// dragging a point, turning the 3D view, stepping, clicking the diagram); the frame cannot reach the network, the
// page, storage, cookies, popups or eval; a program that does not parse, throws, or fails inside a picture is
// reported; the theme follows the page; it fits a phone. WEBKIT=1 for WebKit.
const fs = require('fs'), path = require('path'), assert = require('node:assert/strict');
const {chromium, webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const DIR = path.join(__dirname, '..', '..'), OUT = path.join(process.env.ARTIFACT_DIR || path.join(require('os').tmpdir(), 'knotera-check'), 'viz');
fs.mkdirSync(OUT, {recursive: true});
const TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.woff2': 'font/woff2'};
(async () => {
  const b = await (process.env.WEBKIT ? webkit.launch() : chromium.launch(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {}));
  const ctx = await b.newContext({viewport: {width: 1000, height: 900}, colorScheme: 'light'});
  const requests = [];
  await ctx.route('http://duo.test/**', r => {
    requests.push(r.request().url());
    const f = path.join(DIR, decodeURIComponent(new URL(r.request().url()).pathname).slice(1));
    return fs.existsSync(f) ? r.fulfill({path: f, contentType: TYPES[path.extname(f)] || 'application/octet-stream'}) : r.fulfill({status: 404});
  });
  const p = await ctx.newPage(), errs = [];
  p.on('pageerror', e => errs.push('pageerror ' + e.message));
  await p.goto('http://duo.test/assets/knotera/viz/gallery.html');
  await p.waitForFunction(() => window.__viz && window.__viz.length === 6, null, {timeout: 20000});
  const frame = async id => (await p.locator(`#${id} iframe`).elementHandle()).contentFrame();
  const flat = s => s.replace(/\s+/g, '');
  // the words and maths as read, without the TeX source MathML carries along
  const read = loc => loc.evaluate(el => { const c = el.cloneNode(true); c.querySelectorAll('annotation').forEach(a => a.remove()); return c.textContent; });
  const note = async (f, i = 0) => flat(await read(f.locator('.kv-note').nth(i)));
  const slide = (f, i, v) => f.locator('input[type=range]').nth(i).evaluate((el, v) => { el.value = v; el.dispatchEvent(new Event('input', {bubbles: true})); }, v);

  // 1. All six run, without an error, and say so
  const ready = await p.evaluate(() => Promise.all(window.__viz.map(v => v.ready)));
  assert.deepEqual(ready.map(r => r.ok), [true, true, true, true, true, true], JSON.stringify(ready));
  assert.ok(ready.every(r => !r.errors.length), JSON.stringify(ready));
  for (const v of await p.locator('iframe').all()) assert.equal(await v.getAttribute('sandbox'), 'allow-scripts');

  // 2. ε-N: a smaller ε needs a later N; the divergent sequence has none
  const eps = await frame('epsilon-n');
  assert.match(await note(eps), /N=5/);
  await slide(eps, 0, 0.05); await p.waitForTimeout(150);
  assert.match(await note(eps), /N=30/);
  await eps.locator('.kv-btn', {hasText: '1n'}).click(); await p.waitForTimeout(150);
  assert.match(await note(eps), /无论N取多大/);

  // 3. xⁿ: on [0, 0.8] the whole curve enters the band
  const uni = await frame('uniform-convergence');
  assert.match(await note(uni), /不一致收敛/);
  await uni.locator('.kv-btn', {hasText: '0.8'}).click(); await slide(uni, 0, 30); await p.waitForTimeout(150);
  assert.match(await note(uni), /整条曲线都在带子里.*一致收敛/);

  // 4. Mean value theorem: dragging B changes the chord; the kink with 0 inside has no ξ
  const mvt = await frame('mean-value');
  await p.locator('#mean-value').scrollIntoViewIfNeeded();
  const before = await note(mvt), B = await mvt.locator('[data-h="1"]').boundingBox();
  await p.mouse.move(B.x + B.width / 2, B.y + B.height / 2); await p.mouse.down();
  await p.mouse.move(B.x + B.width / 2 - 120, B.y + B.height / 2, {steps: 6}); await p.mouse.up(); await p.waitForTimeout(150);
  assert.notEqual(await note(mvt), before, 'dragging B changes the secant');
  await mvt.locator('.kv-btn', {hasText: '不可导'}).click(); await p.waitForTimeout(150);
  assert.match(await note(mvt), /找不到ξ.*不可导/);

  // 5. The surface turns when dragged; the plane z = 0 can be shown
  const surf = await frame('partials-not-differentiable');
  const canvas = surf.locator('canvas'), shot = () => canvas.screenshot();
  await p.locator('#partials-not-differentiable').scrollIntoViewIfNeeded();
  const c0 = await shot(), cb = await canvas.boundingBox();
  await p.mouse.move(cb.x + cb.width / 2, cb.y + cb.height / 2); await p.mouse.down();
  await p.mouse.move(cb.x + cb.width / 2 + 90, cb.y + cb.height / 2 + 20, {steps: 6}); await p.mouse.up(); await p.waitForTimeout(150);
  assert.ok(!(await shot()).equals(c0), 'the view turned');
  await surf.locator('.kv-btn', {hasText: '切平面'}).click(); await p.waitForTimeout(150);
  assert.equal(await surf.locator('.kv-btn', {hasText: '切平面'}).getAttribute('aria-pressed'), 'true');

  // 6. Picard: the next step, and the error shrinks near x0
  const pic = await frame('picard');
  const err0 = await note(pic);
  await pic.locator('[data-k="next"]').click(); await pic.locator('[data-k="next"]').click(); await p.waitForTimeout(150);
  assert.match(flat(await read(pic.locator('.kv-step'))), /3\/8/);
  const value = s => { const m = s.match(/0\.5上([\d.]+)/); assert.ok(m, s); return +m[1]; };
  assert.ok(value(await note(pic)) < value(err0) / 5, 'closer after two steps');

  // 7. The diagram: an arrow shows its counterexample
  const map = await frame('differentiability-map');
  await map.locator('.kv-edge').nth(5).click(); await p.waitForTimeout(150);
  assert.match(await read(map.locator('.kv-detail')), /偏导数存在 ⇏ 连续.*反例/);
  await p.locator('#differentiability-map').screenshot({path: path.join(OUT, 'diagram.png')});

  // 8. The sandbox: a program that tries to get out reaches no network, no page, no storage or cookies, no popups, no eval
  // the probe's refusals and the broken programs' errors (sections 8 and 9) may surface as the frames' page errors: meant
  const expected = errs.length, seen = requests.length;
  const probe = `const out = {};
    const attempt = (name, f) => { try { const v = f(); out[name] = v === null || v === undefined ? 'blocked' : 'reached'; } catch (_) { out[name] = 'blocked'; } };
    attempt('eval', () => eval('1 + 1'));
    attempt('function', () => new Function('return 1')());
    attempt('page', () => parent.document.title);
    attempt('storage', () => localStorage.getItem('knotera_check'));
    attempt('cookie', () => document.cookie.includes('knotera_check') ? document.cookie : null);
    attempt('popup', () => window.open('http://duo.test/'));
    attempt('top', () => { top.location.href = 'http://duo.test/'; return 1; });
    new Image().src = 'http://duo.test/leak.png';
    const done = v => { out.fetch = v; K.note('PROBE' + JSON.stringify(out)); };
    fetch('http://duo.test/assets/knotera/viz/kit.js').then(() => done('reached'), () => done('blocked'));`;
  await p.evaluate(async code => {
    document.cookie = 'knotera_check=1; path=/'; localStorage.setItem('knotera_check', '1');   // what it must not read
    const d = document.createElement('div'); document.body.appendChild(d);
    await (await KnoteraViz.mount(d, {code})).ready;
  }, probe);
  const box = p.locator('iframe').last(), inner = await (await box.elementHandle()).contentFrame();
  await inner.locator('.kv-note', {hasText: 'PROBE'}).waitFor({timeout: 5000});
  const result = JSON.parse((await inner.locator('.kv-note', {hasText: 'PROBE'}).textContent()).replace(/^.*?PROBE/, ''));
  await p.waitForTimeout(300);
  assert.deepEqual(result, {eval: 'blocked', function: 'blocked', page: 'blocked', storage: 'blocked', cookie: 'blocked',
                            popup: 'blocked', top: 'blocked', fetch: 'blocked'});
  assert.equal(requests.length, seen, 'the frame made no request at all: ' + requests.slice(seen).join(' '));
  assert.equal(new URL(p.url()).pathname, '/assets/knotera/viz/gallery.html', 'the page was not navigated');
  await box.evaluate(el => el.remove());

  // 9. Broken programs are reported: one that does not parse, one that throws, one picture that fails
  const broken = await p.evaluate(async () => {
    const run = async code => { const d = document.createElement('div'); document.body.appendChild(d);
      const v = await KnoteraViz.mount(d, {code}); const r = await Promise.race([v.ready, new Promise(ok => setTimeout(() => ok({timeout: true}), 4000))]);
      return {...r, errors: [...v.errors]}; };
    return {
      syntax: await run('K.plane({x: [0, 1]}, p => {'),
      thrown: await run('throw new Error("boom")'),
      picture: await run('K.plane({x: [0, 1], y: [0, 1]}, p => { p.fn(x => nope(x)); }); K.note("still here");'),
    };
  });
  assert.equal(broken.syntax.ok, false); assert.ok(broken.syntax.errors.length, JSON.stringify(broken.syntax));
  assert.equal(broken.thrown.ok, false); assert.match(broken.thrown.errors.join(' '), /boom/);
  assert.equal(broken.picture.ok, true); assert.match(broken.picture.errors.join(' '), /nope/);
  await p.waitForTimeout(200); errs.length = expected;

  // 10. The theme follows the page
  await p.click('#theme'); await p.waitForTimeout(300);
  for (const id of ['epsilon-n', 'picard'])
    assert.equal(await (await frame(id)).evaluate(() => getComputedStyle(document.getElementById('root')).getPropertyValue('--paper').trim()), '#211f1c');
  await p.screenshot({path: path.join(OUT, 'dark.png')});

  // 11. A phone: nothing wider than the screen
  await p.setViewportSize({width: 390, height: 844}); await p.waitForTimeout(600);
  assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'the page fits');
  for (const id of ['uniform-convergence', 'partials-not-differentiable', 'differentiability-map'])
    assert.ok(await (await frame(id)).evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), id + ' fits');
  await p.locator('#uniform-convergence').screenshot({path: path.join(OUT, 'phone.png')});

  console.log(`viz check (${process.env.WEBKIT ? 'webkit' : 'chromium'}): six samples, controls, drag, turn, steps, diagram, sandbox, broken programs, theme, phone; errors`, errs.length, errs.join(' | '));
  assert.deepEqual(errs, []);
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
