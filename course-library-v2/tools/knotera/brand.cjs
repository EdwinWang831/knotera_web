// node tools/knotera/brand.cjs — the knotera logo files, all drawn from the one brush stroke below.
// The mark 「一笔结」: a single brush stroke. It lands on the left a little high and heavy (藏锋), runs up into a loop, crosses
// back over itself (a hairline seam shows which strand is on top) and leaves on the right as the horizon, lifting off to a
// point with a few dry streaks (出锋, 飞白). Ink on warm stone paper; in the dark, gold ink (泥金).
// Writes the SVGs to assets/knotera/brand/ and the lockup into knotera.html's margin rail and the account page's header;
// with Playwright available it also renders the PNG icons.
const fs = require('fs'), path = require('path');
const ROOT = path.join(__dirname, '..', '..'), DIR = path.join(ROOT, 'assets', 'knotera', 'brand');
const f = n => +n.toFixed(2);

// ink: where the brush lands, the middle, the dry end (a gradient left to right); grain: the paper's fibres (rgb, opacity)
const THEME = {
  light: {bg: '#e9e4dc', ink: ['#141110', '#231e1a', '#4a4139'], grain: [0.42, 0.37, 0.3, 0.11]},
  dark: {bg: '#1c1a17', ink: ['#f0d898', '#dcb577', '#b8955c'], grain: [0.95, 0.9, 0.82, 0.03]},
};
// cuts: the full stroke from 60 px up; smaller ones get a heavier line, a shorter exit and a wider seam, and no texture
// (paper grain, rough edge, dry streaks). dim: the dry end's colour when there are no dry streaks to lighten it
const CUT = {
  full: {w: 4.6, exit: 14, seam: 0.55, lift: 1.1, texture: true},
  s32: {w: 6, exit: 10, seam: 0.8, lift: 1.1, dim: {light: '#2e2823', dark: '#c9a465'}},
  s16: {w: 7.6, exit: 8, seam: 1.1, lift: 0.7, dim: {light: '#2e2823', dark: '#c9a465'}},
  lockup: {w: 5.4, exit: 46, seam: 0.7, lift: 1.1, dim: {light: '#3a332c', dark: '#b8955c'}},
};

// ---- the centre line, on a 100×100 field: the horizon y = 67 and a loop of r 15 centred on (50, 44.3), as one evenly
// spaced polyline from the left end to the right end (x1; the lockup runs it on under the word)
const bez = (p0, p1, p2, p3, n) => Array.from({length: n + 1}, (_, i) => { const t = i / n, u = 1 - t; return [0, 1].map(k => u * u * u * p0[k] + 3 * u * u * t * p1[k] + 3 * u * t * t * p2[k] + t * t * t * p3[k]); });
const lens = P => P.reduce((a, p, i) => (a.push(i ? a[i - 1] + Math.hypot(p[0] - P[i - 1][0], p[1] - P[i - 1][1]) : 0), a), []);
function resample(P, step = 0.35) {
  const L = lens(P), T = L[L.length - 1], out = [];
  for (let s = 0, i = 1; s <= T; s += step) { while (i < L.length - 1 && L[i] < s) i++; const t = (s - L[i - 1]) / (L[i] - L[i - 1] || 1); out.push([P[i - 1][0] + (P[i][0] - P[i - 1][0]) * t, P[i - 1][1] + (P[i][1] - P[i - 1][1]) * t]); }
  return out;
}
function centre(x1 = 90) {
  const C = [50, 55.5 - Math.sqrt(125)], a0 = Math.atan2(55.5 - C[1], 10), a1 = Math.atan2(55.5 - C[1], -10) - 2 * Math.PI;
  const loop = Array.from({length: 241}, (_, i) => { const a = a0 + (a1 - a0) * i / 240; return [C[0] + 15 * Math.cos(a), C[1] + 15 * Math.sin(a)]; });
  return resample([[10, 67], ...bez([30, 67], [40, 67], [52, 63], [60, 55.5], 80), ...loop.slice(1), ...bez([40, 55.5], [48, 63], [60, 67], [70, 67], 80).slice(1), [x1, 67]]);
}
// where the line crosses itself, as arc lengths: s1 going up (underneath), s2 coming down (on top)
function crossing(P, L) {
  for (let i = 0; i < P.length - 1; i++) for (let j = i + 3; j < P.length - 1; j++) {
    const p = P[i], q = P[i + 1], r = P[j], s = P[j + 1], d = (q[0] - p[0]) * (s[1] - r[1]) - (q[1] - p[1]) * (s[0] - r[0]);
    if (Math.abs(d) < 1e-9) continue;
    const t = ((r[0] - p[0]) * (s[1] - r[1]) - (r[1] - p[1]) * (s[0] - r[0])) / d, u = ((r[0] - p[0]) * (q[1] - p[1]) - (r[1] - p[1]) * (q[0] - p[0])) / d;
    if (t >= 0 && t < 1 && u >= 0 && u < 1) return [L[i] + t * (L[i + 1] - L[i]), L[j] + u * (L[j + 1] - L[j])];
  }
}
const tangents = P => P.map((p, i) => { const a = P[Math.max(0, i - 2)], b = P[Math.min(P.length - 1, i + 2)], dx = b[0] - a[0], dy = b[1] - a[1], l = Math.hypot(dx, dy) || 1; return [dx / l, dy / l]; });
const smooth = (a, r) => a.map((_, i) => { let s = 0, n = 0; for (let k = -r; k <= r; k++) if (a[i + k] !== undefined) { s += a[i + k]; n++; } return s / n; });
const smoothstep = (a, b, x) => { const t = Math.max(0, Math.min(1, (x - a) / (b - a))); return t * t * (3 - 2 * t); };
// a polyline with a width at each point → a filled outline with round ends
function outline(pts, ws) {
  const N = pts.map((p, i) => { const a = pts[Math.max(0, i - 1)], b = pts[Math.min(pts.length - 1, i + 1)], dx = b[0] - a[0], dy = b[1] - a[1], l = Math.hypot(dx, dy) || 1; return [-dy / l, dx / l]; });
  const side = k => pts.map((p, i) => [p[0] + k * N[i][0] * ws[i] / 2, p[1] + k * N[i][1] * ws[i] / 2]);
  const cap = (i, atEnd) => { const r = ws[i] / 2, a = Math.atan2(N[i][1], N[i][0]); return Array.from({length: 9}, (_, k) => { const t = (atEnd ? a : a + Math.PI) - Math.PI * k / 8; return [pts[i][0] + r * Math.cos(t), pts[i][1] + r * Math.sin(t)]; }); };
  return 'M' + [...side(1), ...cap(pts.length - 1, true), ...side(-1).reverse(), ...cap(0, false)].map(p => `${f(p[0])} ${f(p[1])}`).join('L') + 'Z';
}

// ---- the stroke as SVG {defs, body}. id prefixes every id, so several strokes can share a page. c: {ink: [3], dim} as
// colours, CSS ('var(--brush-a)') or a class the page styles ('.ba'); cut: one of CUT; x1: where the line ends
function stroke(id, c, cut, {x1 = 90} = {}) {
  const P0 = centre(x1), L = lens(P0), T = L[L.length - 1], [s1, s2] = crossing(P0, L);
  const P = P0.map((p, i) => [p[0], p[1] - cut.lift * Math.exp(-L[i] / 4.5)]);   // 藏锋: it lands a little high, then settles
  const TAN = tangents(P);
  const ws = smooth(P.map((_, i) => {
    const s = L[i];
    let k = 1 + 0.18 * TAN[i][1];   // 提按: heavier going down the page, lighter going up
    k *= 1 + 0.24 * Math.exp(-(((s - 2.6) / 3.6) ** 2));   // the press where the brush lands
    return cut.w * k * (0.04 + 0.96 * Math.pow(smoothstep(0, cut.exit, T - s), 0.75));   // 出锋: lifts off to a point
  }), 6);
  const idx = (a, b) => P.map((_, i) => i).filter(i => L[i] >= a && L[i] <= b);
  const shape = ix => outline(ix.map(i => P[i]), ix.map(i => ws[i]));
  // two pieces that overlap at the top of the loop: the first passes under the crossing and is cut by the seam, a strip
  // a little wider than the strand on top
  const split = (s1 + s2) / 2, A = shape(idx(0, split + 0.6)), B = shape(idx(split, T));
  const iS = idx(s2 - 9, s2 + 9), seam = outline(iS.map(i => P[i]), iS.map(i => ws[i] + 2 * cut.seam));
  const region = `x="-10" y="0" width="${x1 + 20}" height="100"`;
  const stop = (o, v) => `<stop offset="${o}" ${paintAttr('stop-color', v)}/>`;
  const defs = [`<linearGradient id="${id}i" gradientUnits="userSpaceOnUse" x1="10" y1="0" x2="${x1}" y2="0">${stop(0, c.ink[0])}${stop(0.5, c.ink[1])}${stop(1, c.dim || c.ink[2])}</linearGradient>`,
    `<mask id="${id}s" maskUnits="userSpaceOnUse" ${region}><rect ${region} fill="#fff"/><path d="${seam}" fill="#000"/></mask>`];
  if (cut.texture) {
    // 飞白: near the end the stroke splits into a few streaks, cut out as thin gaps running along it
    const gaps = [[-0.62, 2], [-0.3, 9], [0.02, -3], [0.34, 5]].map(([o, d0]) => {
      const a = T - 17 + d0, ix = idx(a, T);
      const pts = ix.map(i => [P[i][0] - TAN[i][1] * o * ws[i] / 2, P[i][1] + TAN[i][0] * o * ws[i] / 2]);
      return `<path d="${outline(pts, ix.map(i => 0.42 * smoothstep(a, T - 4, L[i]) * Math.min(1, ws[i] / 1.4)))}" fill="#000"/>`;
    }).join('');
    // 毛边: the edge feathers into the paper a little
    defs.push(`<mask id="${id}d" maskUnits="userSpaceOnUse" ${region}><rect ${region} fill="#fff"/>${gaps}</mask>`,
      `<filter id="${id}r" filterUnits="userSpaceOnUse" ${region}><feTurbulence type="fractalNoise" baseFrequency="1.3" numOctaves="2" seed="7" result="n"/><feDisplacementMap in="SourceGraphic" in2="n" scale="0.42" xChannelSelector="R" yChannelSelector="G"/></filter>`);
  }
  const paint = `fill="url(#${id}i)"`;
  const body = `<g${cut.texture ? ` filter="url(#${id}r)"` : ''}><path d="${A}" ${paint} mask="url(#${id}s)"/><path d="${B}" ${paint}${cut.texture ? ` mask="url(#${id}d)"` : ''}/></g>`;
  return {defs: defs.join(''), body};
}
// a colour as an attribute: plain, a CSS variable (style), or a class
const paintAttr = (prop, v) => v[0] === '.' ? `class="${v.slice(1)}"` : /^var/.test(v) ? `style="${prop}:${v}"` : `${prop}="${v}"`;
// the app icon: the tile, its paper grain (full cut only), the stroke
function icon(id, k, cut = CUT.full) {
  const t = THEME[k], s = stroke(id, {ink: t.ink, dim: cut.dim?.[k]}, cut);
  const grain = cut.texture ? `<filter id="${id}p" filterUnits="userSpaceOnUse" x="0" y="0" width="100" height="100"><feTurbulence type="fractalNoise" baseFrequency="1.6" numOctaves="3" seed="3"/><feColorMatrix values="0 0 0 0 ${t.grain[0]}  0 0 0 0 ${t.grain[1]}  0 0 0 0 ${t.grain[2]}  0 0 0 ${t.grain[3]} 0"/><feComposite in2="SourceGraphic" operator="in"/></filter><clipPath id="${id}t"><rect width="100" height="100" rx="22.5"/></clipPath>` : '';
  return `<defs>${s.defs}${grain}</defs><rect width="100" height="100" rx="22.5" fill="${t.bg}"/>${cut.texture ? `<rect width="100" height="100" rx="22.5" fill="#fff" filter="url(#${id}p)" clip-path="url(#${id}t)"/>` : ''}${s.body}`;
}
// the wordmark, outlined (tools/knotera/outline_wordmark.py): font size 100, baseline y = 0
const WORD = (() => { const s = fs.readFileSync(path.join(DIR, 'knotera-wordmark.svg'), 'utf8'); return {d: s.match(/ d="([^"]+)"/)[1], width: +s.match(/viewBox="0 -76 ([\d.]+)/)[1] - 2}; })();
// lockup: the stroke does not stop at the knot but runs on under the word and leaves to a point at its end
const LOCK = {x: 86, base: 60, size: .5};   // the word starts a loop-radius clear of the knot, or the two read as "Q"
function lockup(id, c) {
  const end = LOCK.x + WORD.width * LOCK.size + 8, s = stroke(id, c, CUT.lockup, {x1: end});
  return {box: {x: 5, y: 20, w: end - 2, h: 56}, body: `<defs>${s.defs}</defs>${s.body}
<path transform="translate(${LOCK.x} ${LOCK.base}) scale(${LOCK.size})" d="${WORD.d}" ${paintAttr('fill', c.word)}/>`};
}
const svg = (vb, body, extra = '') => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${vb}"${extra}>\n${body}\n</svg>\n`;
module.exports = {stroke, icon, lockup, centre, lens, crossing, WORD, THEME, CUT};

if (require.main === module) {
  const out = {};
  for (const [k, t] of Object.entries(THEME)) {
    const p = 'k' + k[0], dark = k === 'dark' ? '-dark' : '';   // ids differ per theme, so the files can sit on one page together
    const m = stroke(p + 'm', {ink: t.ink}, CUT.full);
    out[`mark${dark}.svg`] = svg('5 24 88 48', `<defs>${m.defs}</defs>${m.body}`);
    out[`icon-${k}.svg`] = svg('0 0 100 100', icon(p + 'i', k));
    const Lk = lockup(p + 'l', {ink: t.ink, dim: CUT.lockup.dim[k], word: t.ink[1]});
    out[`lockup${dark}.svg`] = svg(`${Lk.box.x} ${Lk.box.y} ${Lk.box.w.toFixed(1)} ${Lk.box.h}`, Lk.body);
  }
  // the favicon follows the browser's theme, in the 16 px cut
  const fav = k => `<g class="${k}">${icon('f' + k[0], k, CUT.s16)}</g>`;
  out['favicon.svg'] = svg('0 0 100 100', `<style>.dark{display:none}@media (prefers-color-scheme: dark){.light{display:none}.dark{display:inline}}</style>\n${fav('light')}\n${fav('dark')}`);
  for (const [n, s] of Object.entries(out)) fs.writeFileSync(path.join(DIR, n), s);
  console.log('svg', Object.keys(out).join(' '));
  // the lockup inlined in the pages: knotera.html's margin rail reads the --brush-* tokens through style attributes; the
  // account page's CSP forbids those, so it gets classes that account.css colours with the same tokens
  const inline = (file, id, c, px, wm) => {
    const R = lockup(id, c), f = path.join(ROOT, file), page = fs.readFileSync(f, 'utf8');
    const tag = `<svg viewBox="${R.box.x} ${R.box.y} ${R.box.w.toFixed(1)} ${R.box.h}" width="${(R.box.w * px).toFixed(1)}" height="${(R.box.h * px).toFixed(1)}" aria-hidden="true">${R.body.replace(/\n/g, '')}</svg>`;
    if (wm.test(page)) { fs.writeFileSync(f, page.replace(wm, (_, a) => a + tag)); console.log('lockup →', file); }
  };
  inline('knotera.html', 'kw', {ink: ['var(--brush-a)', 'var(--brush-b)', 'var(--brush-c)'], word: 'var(--brush-b)'}, 0.34, /(<button class="wm"[^>]*id="shelfBtn"[^>]*>)<svg[\s\S]*?<\/svg>/);
  inline('accounts/index.html', 'ka', {ink: ['.ba', '.bb', '.bc'], word: '.bw'}, 0.4, /(<a class="wm"[^>]*>)<svg[\s\S]*?<\/svg>/);
  // PNGs, if Playwright is around
  let pw; try { pw = require(process.env.PLAYWRIGHT_MODULE || 'playwright'); } catch { console.log('no playwright: PNGs skipped'); process.exit(0); }
  (async () => {
    const b = await pw.chromium.launch(process.env.CHROMIUM_PATH ? {executablePath: process.env.CHROMIUM_PATH} : {});
    const pg = await b.newPage();
    const shot = async (body, px, file) => { await pg.setViewportSize({width: px, height: px}); await pg.setContent(`<body style="margin:0;background:transparent">${svg('0 0 100 100', body, ` width="${px}" height="${px}"`)}</body>`); await pg.screenshot({path: path.join(DIR, file), omitBackground: true, clip: {x: 0, y: 0, width: px, height: px}}); };
    for (const k of ['light', 'dark']) for (const px of [1024, 512, 192]) await shot(icon('p', k), px, `icon-${k}-${px}.png`);
    await shot(icon('p', 'light'), 180, 'apple-touch-icon.png');
    await shot(icon('p', 'light', CUT.s32), 32, 'favicon-32.png');
    await shot(icon('p', 'light', CUT.s16), 16, 'favicon-16.png');
    await b.close(); console.log('png done');
  })();
}
