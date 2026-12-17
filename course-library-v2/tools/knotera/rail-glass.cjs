// node tools/rail-glass.cjs [light|dark] [WxH] — pan the balls under the rail to see the glass over them
const fs = require('fs'), path = require('path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {cachedFont} = require('./fonts.cjs');
const DIR = path.join(__dirname, '..', '..'), OUTROOT = process.env.ARTIFACT_DIR || path.join(require('os').tmpdir(), 'knotera-check');
const TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.mjs': 'text/javascript', '.png': 'image/png'};
const theme = process.argv[2] || 'light', [vw, vh] = (process.argv[3] || '1380x620').split('x').map(Number), phone = vw < 700;
(async () => {
  const b = await chromium.launch({...(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {})});
  const ctx = await b.newContext({viewport: {width: vw, height: vh}, deviceScaleFactor: 2, colorScheme: theme, isMobile: phone, hasTouch: phone});
  await ctx.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, async r => { const u = r.request().url(); try { return r.fulfill({path: cachedFont(u), contentType: u.includes('googleapis') ? 'text/css' : 'font/woff2', headers: {'access-control-allow-origin': '*'}}); } catch { return r.abort(); } });
  await ctx.route('http://duo.test/**', r => { const p = decodeURIComponent(new URL(r.request().url()).pathname).slice(1) || 'knotera.html', f = path.join(DIR, p);
    return fs.existsSync(f) ? r.fulfill({path: f, contentType: TYPES[path.extname(f)] || 'application/octet-stream'}) : r.fulfill({status: 404}); });
  const pg = await ctx.newPage(); let errors = 0; pg.on('pageerror', e => { errors++; console.log('pageerror', e.message); });
  await pg.goto('http://duo.test/knotera.html#home'); await pg.waitForTimeout(3500);
  // move the camera so the cluster sits over the rail (left side / top on a phone), without inertia
  await pg.evaluate(p => { const w = document.getElementById('world'); w.dispatchEvent(new WheelEvent('wheel', {bubbles: true, cancelable: true, deltaX: p ? 1 : 560, deltaY: p ? 330.5 : 0, clientX: 200, clientY: 300})); }, phone);
  await pg.waitForTimeout(500);
  await pg.screenshot({path: path.join(OUTROOT, `canvas/glass-${theme}-${vw}.png`)});
  console.log(theme, vw, 'errors', errors);
  await b.close();
})();
