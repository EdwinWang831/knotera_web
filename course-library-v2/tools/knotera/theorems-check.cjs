// node tools/knotera/theorems-check.cjs — 拆定理 (assets/knotera/viz/theorems.html): the five theorems run in their
// sandboxes without an error; every condition is a switch that turns off alone and comes back; each counterexample
// says what it should, with the numbers its program computed (a limit along a parabola, an extreme value that is or
// is not reached, δ shrinking towards 0, a value that is skipped, two orders of limits that disagree); dragging and
// the sliders change them; the kit's K.theorem keeps one condition off at a time; the theme follows the page; it fits
// a phone. WEBKIT=1 for WebKit.
const fs = require('fs'), path = require('path'), assert = require('node:assert/strict');
const {chromium, webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const DIR = path.join(__dirname, '..', '..'), OUT = path.join(process.env.ARTIFACT_DIR || path.join(require('os').tmpdir(), 'knotera-check'), 'theorems');
fs.mkdirSync(OUT, {recursive: true});
const TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.woff2': 'font/woff2'};
const IDS = ['polar-bound', 'extreme-value', 'uniform-continuity', 'intermediate-value', 'iterated-limits'];
(async () => {
  const b = await (process.env.WEBKIT ? webkit.launch() : chromium.launch(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {}));
  const ctx = await b.newContext({viewport: {width: 1000, height: 900}, colorScheme: 'light'});
  await ctx.route('http://duo.test/**', r => {
    const f = path.join(DIR, decodeURIComponent(new URL(r.request().url()).pathname).slice(1));
    return fs.existsSync(f) ? r.fulfill({path: f, contentType: TYPES[path.extname(f)] || 'application/octet-stream'}) : r.fulfill({status: 404});
  });
  const p = await ctx.newPage(), errs = [];
  p.on('pageerror', e => errs.push('pageerror ' + e.message));
  await p.goto('http://duo.test/assets/knotera/viz/theorems.html');
  await p.waitForFunction(() => window.__viz && window.__viz.length === 5, null, {timeout: 30000});
  const frame = async id => (await p.locator(`#${id} iframe`).elementHandle()).contentFrame();
  const flat = s => s.replace(/\s+/g, '');
  // the words and maths as read, without the TeX source MathML carries along
  const read = loc => loc.evaluate(el => { const c = el.cloneNode(true); c.querySelectorAll('annotation').forEach(a => a.remove()); return c.textContent; });
  const note = async (f, i = 0) => flat(await read(f.locator('.kv-note').nth(i)));
  const status = async f => flat(await read(f.locator('.kv-thm-s')));
  const num = s => +s.replace('−', '-');
  const slide = (f, i, v) => f.locator('input[type=range]').nth(i).evaluate((el, v) => { el.value = v; el.dispatchEvent(new Event('input', {bubbles: true})); }, v);
  // a frame out of sight is not redrawn (the browser holds back its animation frames): bring a theorem into view first
  const show = id => p.locator('#' + id).scrollIntoViewIfNeeded();
  const settle = () => p.waitForTimeout(200);
  const pressed = async f => f.locator('.kv-cond').evaluateAll(list => list.map(b => b.getAttribute('aria-pressed')));
  // switch a condition off (or back on) by its position
  const flip = async (f, i) => { await f.locator('.kv-cond').nth(i).click(); await settle(); };
  const drag = async (f, handle, dx, dy) => {
    const box = await f.locator(`[data-h="${handle}"]`).boundingBox();
    await p.mouse.move(box.x + box.width / 2, box.y + box.height / 2); await p.mouse.down();
    await p.mouse.move(box.x + box.width / 2 + dx, box.y + box.height / 2 + dy, {steps: 8}); await p.mouse.up(); await settle();
  };

  // 1. All five run, without an error, in sandboxes
  const ready = await p.evaluate(() => Promise.all(window.__viz.map(v => v.ready)));
  assert.deepEqual(ready.map(r => r.ok), [true, true, true, true, true], JSON.stringify(ready));
  assert.ok(ready.every(r => !r.errors.length), JSON.stringify(ready));
  for (const v of await p.locator('iframe').all()) assert.equal(await v.getAttribute('sandbox'), 'allow-scripts');
  assert.equal(await p.locator('#toc a').count(), 5);

  // 2. Every condition is a switch: all hold at first; one turned off alone, the conclusion says it is broken; back on
  const counts = {};
  for (const id of IDS) {
    const f = await frame(id), n = await f.locator('.kv-cond').count();
    counts[id] = n;
    assert.ok(n >= 2, id);
    assert.deepEqual(await pressed(f), Array(n).fill('true'), id);
    assert.match(await status(f), /^✓/, id);
    const base = await note(f);
    for (let i = 0; i < n; i++) {
      await flip(f, i);
      assert.deepEqual(await pressed(f), Array.from({length: n}, (_, k) => String(k !== i)), `${id}: only condition ${i} is off`);
      assert.match(await status(f), /^✗这个反例里/, id);
      assert.notEqual(await note(f), base, `${id}: condition ${i} shows its own counterexample`);
      await f.locator('.kv-cond').nth(i).screenshot({path: path.join(OUT, `${id}-switch-${i}.png`)});
      await flip(f, i);
      assert.deepEqual(await pressed(f), Array(n).fill('true'), id);
      assert.equal(await note(f), base, `${id}: back to the theorem`);
    }
  }
  assert.deepEqual(counts, {'polar-bound': 2, 'extreme-value': 3, 'uniform-continuity': 3, 'intermediate-value': 2, 'iterated-limits': 2});

  // 3. Polar coordinates: a bound for all θ that tends to 0; without "all θ", every ray tends to 0 and the limit still fails
  const polar = await frame('polar-bound');
  await show('polar-bound');
  assert.match(await note(polar), /g\(r\)=r对所有θ都管用.*r=0\.1时约0\.038.*所以lim⁡?f=0/);
  await flip(polar, 0);
  assert.match(await note(polar), /x2yx4\+y2/);
  assert.match(await note(polar), /红线在每个r上都约等于0\.5.*f\(0\.1,0\.01\)=0\.5，f\(0\.001,10−6\)=0\.5。所以极限不存在/);
  assert.match(await status(polar), /极限不存在/);
  await slide(polar, 0, 2); await settle();
  assert.match(await note(polar), /θ=2°这条射线/);
  await polar.locator('.kv-view').screenshot({path: path.join(OUT, 'polar-uniform-off.png')});
  await flip(polar, 0); await flip(polar, 1);
  assert.match(await note(polar), /界与θ无关，可它不趋于0.*k=1时是0\.5，k=0时是0/);
  await flip(polar, 1);

  // 4. Extreme values: reached on the closed disk; on the open one f gets close to √2 and never reaches it
  const ext = await frame('extreme-value');
  await show('extreme-value');
  assert.match(await note(ext), /最大值1\.4142、最小值−1\.4142都在边界上取到/);
  const fP = async () => num((await note(ext)).match(/f\(P\)=([−\d.]+)/)[1]);
  await drag(ext, 0, 260, -260);
  const reached = await fP();
  assert.ok(reached > 1.3 && reached <= Math.SQRT2 + 1e-9, 'dragged to the edge: ' + reached);
  await flip(ext, 1);
  assert.match(await note(ext), /开圆盘.*取不到最大值/);
  const open = await fP();
  assert.ok(open < reached && open > 1.3, `held inside the open disk: ${open} < ${reached}`);
  await p.locator('#extreme-value').screenshot({path: path.join(OUT, 'extreme-open.png')});
  await flip(ext, 1); await flip(ext, 0);
  assert.match(await note(ext), /f\(10,0\)=10，f\(1000,0\)=1000。f无界/);
  await flip(ext, 0); await flip(ext, 2);
  assert.match(await note(ext), /f\(0\.1,0\)=100，f\(0\.01,0\)=10000，越靠近原点越大/);
  await flip(ext, 2);

  // 5. Uniform continuity: δ has a positive floor on the closed bounded disk; without a condition it shrinks towards 0
  const uc = await frame('uniform-continuity');
  await show('uniform-continuity');
  const floor = async () => +(await note(uc)).match(/最小约为([\d.]+)/)[1];
  const at3 = async () => (await note(uc)).match(/处的δ约为([\d.e-]+)、([\d.e-]+)、([\d.e-]+)/).slice(1).map(Number);
  const low = await floor();
  assert.ok(low > 0.12 && low < 0.2, 'ε = 0.3: δ ≥ about 1 − √0.7 = 0.163 on the disk: ' + low);
  await slide(uc, 0, 0.6); await settle();
  assert.ok(await floor() > low, 'a larger ε allows a larger δ');
  await slide(uc, 0, 0.3); await settle();
  for (const [i, last] of [[0, 0.003], [1, 1e-4], [2, 0.02]]) {
    await flip(uc, i);
    const d = await at3();
    assert.ok(d[0] > d[1] && d[1] > d[2] && d[2] > 0 && d[2] < last, `condition ${i} off: δ shrinks ${d}`);
    await flip(uc, i);
  }
  await flip(uc, 2);
  assert.deepEqual(await at3(), [0.5, 0.1, 0.01], 'by a jump, δ is the distance to it');
  await flip(uc, 2);

  // 6. Intermediate values: met on the way from P₁ to P₂; skipped by two separate pieces, or by a jump
  const iv = await frame('intermediate-value');
  await show('intermediate-value');
  assert.match(await note(iv), /c=0。.*P0=\(0,0\)处f\(P0\)=0/);
  await flip(iv, 0);
  assert.match(await note(iv), /左边f的值约在\[−1\.33,−0\.28\]，右边约在\[0\.28,1\.33\].*D中没有一点取到它/);
  await slide(iv, 0, 0.1); await settle();
  assert.match(await note(iv), /这个c在其中一块的值里，取得到/);
  await slide(iv, 0, 0.5); await settle();
  await flip(iv, 0); await flip(iv, 1);
  assert.match(await note(iv), /红线x=0处跳跃.*c正好被跳过，D中没有一点取到它/);
  await p.locator('#intermediate-value').screenshot({path: path.join(OUT, 'intermediate-jump.png')});
  await flip(iv, 1);

  // 7. Iterated limits: equal to the double limit; 1 against −1 without it; no inner limit, unless the order changes
  const it = await frame('iterated-limits');
  await show('iterated-limits');
  const order = async i => { await it.locator('.kv-seg .kv-btn').nth(i).click(); await settle(); };
  assert.match(await note(it), /得到φ\(s\)=0\.36.*再让s→0，得到0。重极限也是0/);
  await flip(it, 0);
  assert.match(await note(it), /得到1。另一种次序得到−1。两种次序不相等/);
  await order(1);
  assert.match(await note(it), /得到ψ\(s\)=−1.*得到−1。另一种次序得到1/);
  await order(0); await flip(it, 0); await flip(it, 1);
  assert.match(await note(it), /无限振荡.*累次极限也就不存在.*可重极限存在/);
  await order(1);
  assert.match(await note(it), /累次极限0正好等于重极限/);
  await order(0); await flip(it, 1);

  // 8. K.theorem itself: one condition off at a time, set() and an unknown id, a condition without `off` struck through
  const probe = `const t = K.theorem({given: [{id: 'a', label: '条件 A', off: '没有 A'}, {id: 'b', label: '条件 B', breaks: 'B 坏了'}], then: '结论'});
    K.note(() => 'VALUE' + JSON.stringify(t.value)); window.__t = t;`;
  await p.evaluate(async code => { const d = document.createElement('div'); d.id = 'probe'; document.body.appendChild(d); await (await KnoteraViz.mount(d, {code})).ready; }, probe);
  const pf = await (await p.locator('#probe iframe').elementHandle()).contentFrame();
  const value = async () => (await read(pf.locator('.kv-note'))).replace('VALUE', '');
  assert.equal(await value(), 'null');
  await pf.locator('.kv-cond').nth(0).click(); await settle();
  assert.equal(await value(), '"a"');
  assert.match(flat(await read(pf.locator('.kv-cond').nth(0))), /✗没有A/);
  assert.match(await status(pf), /✗这个反例里不成立/);
  await pf.locator('.kv-cond').nth(1).click(); await settle();
  assert.equal(await value(), '"b"', 'turning B off brings A back');
  assert.deepEqual(await pressed(pf), ['true', 'false']);
  assert.equal(await pf.locator('.kv-cond.kv-struck').count(), 1, 'B has no `off`: struck through');
  assert.match(await status(pf), /✗B坏了/);
  await pf.locator('.kv-cond').nth(1).click(); await settle();
  assert.equal(await value(), 'null');
  await pf.evaluate(() => { window.__t.set('a'); }); await settle();
  assert.equal(await value(), '"a"');
  await pf.evaluate(() => { window.__t.set('nope'); }); await settle();
  assert.equal(await value(), 'null');
  assert.deepEqual(await pressed(pf), ['true', 'true']);
  await p.locator('#probe').evaluate(el => el.remove());
  // the example the model is shown (REFERENCE.md) runs, and each switch gives its counterexample
  const example = fs.readFileSync(path.join(DIR, 'assets', 'knotera', 'viz', 'REFERENCE.md'), 'utf8').split('```js').slice(1).map(s => s.split('```')[0]).find(s => s.includes('K.theorem('));
  assert.ok(example, 'REFERENCE.md shows K.theorem');
  const ran = await p.evaluate(async code => { const d = document.createElement('div'); d.id = 'example'; document.body.appendChild(d);
    const v = await KnoteraViz.mount(d, {code}); const r = await v.ready; return {...r, errors: [...v.errors]}; }, example);
  assert.deepEqual(ran, {ok: true, errors: []});
  const ef = await (await p.locator('#example iframe').elementHandle()).contentFrame();
  await p.locator('#example').scrollIntoViewIfNeeded();
  assert.match(await note(ef), /1≤f≤3/);
  for (const i of [0, 1]) { await flip(ef, i); assert.match(await note(ef), /f\(0\.01\)=100，f\(0\.001\)=1000/); await flip(ef, i); }
  assert.equal(await ef.locator('.kv-err').count(), 0);
  await p.locator('#example').evaluate(el => el.remove());

  // 9. The theme follows the page
  await p.click('#theme'); await p.waitForTimeout(300);
  for (const id of ['polar-bound', 'iterated-limits'])
    assert.equal(await (await frame(id)).evaluate(() => getComputedStyle(document.getElementById('root')).getPropertyValue('--paper').trim()), '#211f1c');
  await p.locator('#extreme-value').screenshot({path: path.join(OUT, 'dark.png')});

  // 10. A phone: nothing wider than the screen, the conditions wrap
  await p.setViewportSize({width: 390, height: 844}); await p.waitForTimeout(600);
  assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'the page fits');
  for (const id of IDS) assert.ok(await (await frame(id)).evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), id + ' fits');
  await p.locator('#polar-bound').screenshot({path: path.join(OUT, 'phone.png')});

  console.log(`theorems check (${process.env.WEBKIT ? 'webkit' : 'chromium'}): five theorems, switches, counterexamples, drag, sliders, K.theorem, theme, phone; errors`, errs.length, errs.join(' | '));
  assert.deepEqual(errs, []);
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
