// node tools/canvas-check.cjs [light|dark] [WxH] — the endless shelf: pan, glide, wheel zoom, pinch-free buttons, fit, a throw that swings back
const fs = require('fs'), path = require('path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {cachedFont} = require('./fonts.cjs');
const DIR = path.join(__dirname, '..', '..'), OUTROOT = process.env.ARTIFACT_DIR || path.join(require('os').tmpdir(), 'knotera-check'), OUT = path.join(OUTROOT, 'canvas'); fs.mkdirSync(OUT, {recursive: true});
const TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.mjs': 'text/javascript', '.png': 'image/png'};
const theme = process.argv[2] || 'light', [vw, vh] = (process.argv[3] || '1380x620').split('x').map(Number), tag = `${theme}-${vw}`;
(async () => {
  const b = await chromium.launch({...(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {})});
  const ctx = await b.newContext({viewport: {width: vw, height: vh}, colorScheme: theme});
  await ctx.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, async r => { const u = r.request().url(); try { return r.fulfill({path: cachedFont(u), contentType: u.includes('googleapis') ? 'text/css' : 'font/woff2', headers: {'access-control-allow-origin': '*'}}); } catch { return r.abort(); } });
  await ctx.route('http://duo.test/**', r => { const p = decodeURIComponent(new URL(r.request().url()).pathname).slice(1) || 'knotera.html', f = path.join(DIR, p);
    return fs.existsSync(f) ? r.fulfill({path: f, contentType: TYPES[path.extname(f)] || 'application/octet-stream'}) : r.fulfill({status: 404}); });
  const pg = await ctx.newPage(); let errors = 0;
  pg.on('pageerror', e => { errors++; console.log('pageerror', e.message); }); pg.on('console', m => m.type() === 'error' && (errors++, console.log('console', m.text())));
  await pg.goto('http://duo.test/knotera.html'); await pg.waitForTimeout(1800);
  const shots = []; const snap = async label => { const f = path.join(OUT, `${tag}-${shots.length}.png`); await pg.screenshot({path: f}); shots.push({label, f}); };
  const st = () => pg.evaluate(() => { const bs = [...document.querySelectorAll('.sring .rbox')].map(e => { const r = e.getBoundingClientRect(); return {x: r.x + r.width / 2, y: r.y + r.height / 2, w: r.width}; }); const z = document.querySelector('.zoom .zk').textContent;
    let gap = 1e9; for (let i = 0; i < bs.length; i++) for (let j = i + 1; j < bs.length; j++) gap = Math.min(gap, Math.hypot(bs[i].x - bs[j].x, bs[i].y - bs[j].y) - 0.43 * (bs[i].w + bs[j].w));
    const cx = bs.reduce((a, b) => a + b.x, 0) / bs.length, cy = bs.reduce((a, b) => a + b.y, 0) / bs.length, spread = Math.max(...bs.map(b => Math.hypot(b.x - cx, b.y - cy)));
    const vis = bs.filter(b => b.x - b.w / 2 >= 0 && b.x + b.w / 2 <= innerWidth && b.y + b.w / 2 <= innerHeight).length;
    return {zoom: z, cx: Math.round(cx), cy: Math.round(cy), gap: Math.round(gap), spread: Math.round(spread), vis, w: Math.round(bs[0].w)}; });
  await pg.click('#shelfBtn'); await pg.waitForTimeout(2600); await snap('书架出现'); console.log('open', JSON.stringify(await st()));
  await pg.mouse.move(vw - 5, vh - 60); await pg.waitForTimeout(6000); await snap('飘 6 秒'); console.log('after 6s', JSON.stringify(await st()));
  // pan: drag the empty space (top-left corner area under the header) and let go with speed
  const ex = 140, ey = 110;
  await pg.mouse.move(ex, ey); await pg.mouse.down(); for (let i = 1; i <= 10; i++) { await pg.mouse.move(ex + i * 22, ey + i * 9); await pg.waitForTimeout(16); } await pg.mouse.up();
  const a1 = await st(); await pg.waitForTimeout(700); const a2 = await st(); await snap('拖动画布，松手滑行');
  console.log('pan', JSON.stringify(a1), 'glide px', Math.round(Math.hypot(a2.cx - a1.cx, a2.cy - a1.cy)));
  // wheel zoom in at a ball
  const {x: bx, y: by} = await pg.evaluate(() => { const rs = [...document.querySelectorAll('.sring .rbox')].map(e => e.getBoundingClientRect()).filter(r => r.x > 0 && r.right < innerWidth && r.y > 0 && r.bottom < innerHeight); const r = rs[0]; return {x: r.x + r.width / 2, y: r.y + r.height / 2}; });
  await pg.evaluate(() => document.addEventListener('wheel', e => console.log('wheel', e.target.className, e.deltaY, e.defaultPrevented), true)); pg.on('console', m => m.text().startsWith('wheel') && console.log(m.text())); await pg.mouse.move(bx + 40, by + 10); for (let i = 0; i < 4; i++) { await pg.mouse.wheel(0, -100); await pg.waitForTimeout(60); console.log('z', (await st()).zoom); } await pg.waitForTimeout(600);
  const {x: bx2, y: by2} = await pg.evaluate(([x, y]) => { const r = [...document.querySelectorAll('.sring .rbox')].map(e => e.getBoundingClientRect()).sort((a, b) => Math.hypot(a.x + a.width / 2 - x, a.y + a.height / 2 - y) - Math.hypot(b.x + b.width / 2 - x, b.y + b.height / 2 - y))[0]; return {x: r.x + r.width / 2, y: r.y + r.height / 2}; }, [bx, by]);
  await snap('滚轮放大'); console.log('zoom in', JSON.stringify(await st()), 'ball stayed near cursor', Math.round(Math.hypot(bx2 - bx, by2 - by)));
  await pg.mouse.move(vw - 5, vh - 60);
  for (let i = 0; i < 3; i++) { await pg.click('.zoom [data-zoom="-1"]'); await pg.waitForTimeout(120); } await pg.waitForTimeout(700); await snap('点 − 三次'); console.log('zoom out', JSON.stringify(await st()));
  // throw one ball far away: it should swing back
  const c = await pg.evaluate(() => { const r = document.querySelector('.sring[data-sub="rv"] .rbox').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; });
  await pg.mouse.move(c[0], c[1]); await pg.mouse.down(); for (let i = 1; i <= 6; i++) { await pg.mouse.move(c[0] + i * 40, c[1] + i * 8); await pg.waitForTimeout(12); } await pg.mouse.up(); await pg.mouse.move(vw - 5, vh - 60);
  await pg.waitForTimeout(350); const t1 = await st(); await snap('扔远 350ms'); await pg.waitForTimeout(3500); const t2 = await st(); await snap('被拉回来');
  console.log('throw spread', t1.spread, '→', t2.spread, 'gap', t2.gap);
  await pg.mouse.dblclick(130, vh - 50); await pg.waitForTimeout(900); await snap('双击空白 回到全部'); console.log('fit', JSON.stringify(await st()));
  await pg.keyboard.press('='); await pg.waitForTimeout(600); console.log('key =', (await st()).zoom); await pg.keyboard.press('0'); await pg.waitForTimeout(700); console.log('key 0', (await st()).zoom);
  await pg.click('.sring[data-sub="ma"]', {force: true}); await pg.waitForTimeout(1200); await snap('打开科目');
  await pg.click('[data-hback]'); await pg.waitForTimeout(1000);
  await pg.click('.sring[data-sub="ma"]', {force: true}); await pg.waitForTimeout(1000); await pg.click('.cont'); await pg.waitForTimeout(2400);
  // pan far away, then read, then come back: the book must land in a ball on screen
  await pg.evaluate(() => {}); await pg.click('#shelfBtn'); await pg.waitForTimeout(2600);
  await pg.mouse.move(200, 120); await pg.mouse.down(); await pg.mouse.move(900, 500, {steps: 12}); await pg.waitForTimeout(200); await pg.mouse.up(); await pg.waitForTimeout(400);
  console.log('panned away', JSON.stringify(await st()));
  await pg.click('#pageBtn'); await pg.waitForTimeout(2400);
  await pg.click('#shelfBtn'); await pg.waitForTimeout(700); await snap('走远后回书架 700ms'); await pg.waitForTimeout(1800); await snap('走远后回书架');
  console.log(tag, 'back', JSON.stringify(await st()), 'errors', errors);
  const sheet = await b.newPage({viewport: {width: 1400, height: 900}}); const w = 684;
  await sheet.setContent(`<body style="margin:0;padding:10px;background:#222;display:grid;grid-template-columns:repeat(2,${w}px);gap:8px;font:13px sans-serif;color:#ddd">${shots.map(s => `<figure style="margin:0"><img src="data:image/png;base64,${fs.readFileSync(s.f).toString('base64')}" style="width:${w}px;display:block"><figcaption>${s.label}</figcaption></figure>`).join('')}</body>`);
  await sheet.screenshot({path: path.join(OUTROOT, `canvas-${tag}.png`), fullPage: true});
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
