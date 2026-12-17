// node tools/drag-fold.cjs — drag the fold with a real mouse: does the edge stay under the pointer, are the steps even,
// does it stay where you let go (even at 150°), does a flick finish it, and does it ignore the mouse once released
const fs = require('fs'), path = require('path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {cachedFont} = require('./fonts.cjs');
const DIR = path.join(__dirname, '..', '..'), OUTROOT = process.env.ARTIFACT_DIR || path.join(require('os').tmpdir(), 'knotera-check');
const TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.mjs': 'text/javascript', '.png': 'image/png'};
const [vw, vh] = (process.argv[2] || '1380x620').split('x').map(Number);
(async () => {
  const b = await chromium.launch({...(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {})});
  const ctx = await b.newContext({viewport: {width: vw, height: vh}});
  await ctx.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, async r => { const u = r.request().url(); try { return r.fulfill({path: cachedFont(u), contentType: u.includes('googleapis') ? 'text/css' : 'font/woff2', headers: {'access-control-allow-origin': '*'}}); } catch { return r.abort(); } });
  await ctx.route('http://duo.test/**', r => { const p = decodeURIComponent(new URL(r.request().url()).pathname).slice(1) || 'knotera.html', f = path.join(DIR, p);
    return fs.existsSync(f) ? r.fulfill({path: f, contentType: TYPES[path.extname(f)] || 'application/octet-stream'}) : r.fulfill({status: 404}); });
  const pg = await ctx.newPage(); let errors = 0; pg.on('pageerror', e => { errors++; console.log('pageerror', e.message); });
  await pg.goto('http://duo.test/knotera.html?debug'); await pg.waitForTimeout(2000);
  const ang = () => pg.evaluate(() => Math.round(-(+(document.getElementById('leafR').style.transform.match(/-?[\d.]+/) || [0])[0]) * 10) / 10);
  const hx = () => pg.evaluate(() => { const r = document.getElementById('handle').getBoundingClientRect(); return r.x + r.width / 2; });
  const hy = () => pg.evaluate(() => { const r = document.getElementById('handle').getBoundingClientRect(); return r.y + r.height / 2; });
  const drag = async (to, n, dtMs, hold = 0) => {
    const x0 = await hx(), y = await hy(); await pg.mouse.move(x0, y); await pg.mouse.down();
    const steps = [], offs = []; let prev = await ang();
    for (let i = 1; i <= n; i++) { const x = x0 + (to - x0) * i / n; await pg.mouse.move(x, y); await pg.waitForTimeout(dtMs); const a = await ang(); steps.push(+(a - prev).toFixed(1)); prev = a; offs.push(Math.round(await hx() - x)); }
    if (hold) await pg.waitForTimeout(hold);
    const atRelease = await ang(); await pg.mouse.up(); return {steps, offs, atRelease};
  };
  // 1) a slow, steady drag from open to about 150°, pause, let go
  let r = await drag(560, 30, 30, 250);
  await pg.waitForTimeout(900); const after = await ang();
  console.log('slow drag  angle steps', r.steps.join(' '));
  console.log('           edge − pointer (px)', r.offs.join(' '), '| worst', Math.max(...r.offs.map(Math.abs)));
  console.log('           released at', r.atRelease, '° → 0.9 s later', after, '°', Math.abs(after - r.atRelease) < 3 ? 'OK stays' : 'MOVED');
  for (let i = 0; i < 8; i++) await pg.mouse.move(700 + i * 50, 300); await pg.waitForTimeout(300);
  console.log('           mouse moved without a button →', await ang(), '°', (await ang()) === after ? 'OK ignored' : 'BUG follows');
  const flick = async dx => { const x0 = await hx(), y = await hy(); await pg.mouse.move(x0, y); await pg.mouse.down(); const t = Date.now(); for (let i = 1; i <= 3; i++) await pg.mouse.move(x0 + dx * i / 3, y); const ms = Date.now() - t; await pg.mouse.up(); console.log(`  (flick ${dx}px in ${ms}ms ≈ ${Math.round(Math.abs(dx) / ms * 1000)} px/s)`); };
  // 2) grab again and flick back open (about 0.1 s, as a hand does)
  await flick(520);
  await pg.waitForTimeout(1200); console.log('flick open → ', await ang(), '°', (await ang()) < 1 ? 'OK opened' : 'did not finish');
  // 3) flick shut
  await flick(-700);
  await pg.waitForTimeout(1500); console.log('flick shut → ', await ang(), '°', (await ang()) > 179 ? 'OK shut' : 'did not finish', 'errors', errors);
  await b.close();
})();
