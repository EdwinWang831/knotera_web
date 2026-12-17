// node site/home/brand.cjs — puts knotera's mark 「一笔结」 on the home page: the lockup in the header and at the end of the
// story, the same lockup written out in one stroke while the scene loads, and the favicon. The stroke is the app's own
// (course-library-v2/tools/knotera/brand.cjs); here its colours are the page's --brush-* tokens, so it follows the theme.
const fs = require('fs'), path = require('path');
const brand = require('../../course-library-v2/tools/knotera/brand.cjs');
const PAGE = path.join(__dirname, 'index.html'), OUT = path.join(__dirname, 'brand');
const SRC = path.join(__dirname, '..', '..', 'course-library-v2', 'assets', 'knotera', 'brand');
const INK = {ink: ['var(--brush-a)', 'var(--brush-b)', 'var(--brush-c)'], word: 'var(--brush-b)'};
const f = n => +n.toFixed(2);
// the pen's pace: as in the page's CSS, 1.4 s on cubic-bezier(.55, .05, .35, 1) after .15 s
const PEN = {delay: .15, dur: 1.4, ease: [.55, .05, .35, 1]};
// the time at which an eased animation has got a fraction y of the way
function timeAt(y, [x1, y1, x2, y2]) {
  const b = (u, a, c) => 3 * (1 - u) * (1 - u) * u * a + 3 * (1 - u) * u * u * c + u * u * u;
  let lo = 0, hi = 1;
  for (let i = 0; i < 40; i++) { const u = (lo + hi) / 2; if (b(u, y1, y2) < y) lo = u; else hi = u; }
  return b((lo + hi) / 2, x1, x2);
}

// the lockup as an inline SVG; `written`: drawn by a pen running along the stroke's centre line, the word coming after it.
// The stroke is two pieces that overlap where it crosses itself, so each has its own pen: the one that passes on top is
// only uncovered when the pen gets there the second time. Both pens' dashes count in fractions of the whole line, so one
// animation of stroke-dashoffset from 1 to 0 (the page's CSS) drives them together. The hairline seam that shows which
// strand is on top is held back until the pen comes over the crossing, or the strand underneath would show a break.
function lockup(id, cls, written = false) {
  const L = brand.lockup(id, INK), vb = `${L.box.x} ${L.box.y} ${L.box.w.toFixed(1)} ${L.box.h}`;
  let body = L.body.replace(/\n/g, '');
  if (written) {
    const at = body.indexOf('<path transform='), [defs, stroke] = body.slice(0, at).split('</defs>');
    const [under, over] = stroke.match(/<path [^>]*\/>/g);
    const P = brand.centre(L.box.w + 2), S = brand.lens(P), T = S[S.length - 1], [s1, s2] = brand.crossing(P, S), split = (s1 + s2) / 2;
    const d = from => P.filter((_, i) => S[i] >= from).map(([x, y], i) => `${i ? 'L' : 'M'}${f(x)} ${f(y)}`).join('');
    const rest = f((T - split + .5) / T), region = `x="-10" y="0" width="${f(L.box.w + 40)}" height="100"`;
    const pen = (m, from, len) => `<mask id="${id}${m}" maskUnits="userSpaceOnUse" ${region}><path class="pen" d="${d(from)}" pathLength="${len}" stroke-dasharray="${len} ${f(1 + len)}" stroke-dashoffset="1" fill="none" stroke="#fff" stroke-width="11" stroke-linecap="round" stroke-linejoin="round"/></mask>`;
    const seamAt = f(PEN.delay + PEN.dur * timeAt(s2 / T, PEN.ease));
    const held = defs.replace(new RegExp(`(<mask id="${id}s"[^>]*>.*?<path )`), `$1class="seam" style="animation-duration:${seamAt}s" `);
    body = `${held}${pen('a', 0, 1)}${pen('b', split - .5, rest)}</defs><g><g mask="url(#${id}a)">${under}</g><g mask="url(#${id}b)">${over}</g></g>`
      + body.slice(at).replace('<path ', '<path class="word" ');
  }
  return `<svg class="${cls}" viewBox="${vb}" role="img" aria-label="knotera">${body}</svg>`;
}

let page = fs.readFileSync(PAGE, 'utf8');
const put = (name, svg) => {
  const re = new RegExp(`(<!--brand:${name}-->)[\\s\\S]*?(<!--/brand:${name}-->)`);
  if (!re.test(page)) throw new Error(`no <!--brand:${name}--> in index.html`);
  page = page.replace(re, (_, a, b) => a + svg + b);
};
put('header', lockup('kh', 'lockup'));
put('loader', lockup('kl', 'lockup', true));
put('end', lockup('ke', 'lockup'));
fs.writeFileSync(PAGE, page);
fs.mkdirSync(OUT, {recursive: true});
for (const file of ['favicon.svg', 'favicon-32.png', 'apple-touch-icon.png']) fs.copyFileSync(path.join(SRC, file), path.join(OUT, file));
console.log('lockup → index.html (header, loader, end); favicon → brand/');
