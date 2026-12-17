// node tools/knotera/bundle.cjs [out.html] — knotera.html as one self-contained file (page images, data, KaTeX and its fonts
// inlined; PDF.js from jsDelivr, loaded only when a PDF is opened). Default output: <tmp>/knotera-fold.html.
const fs = require('fs'), os = require('os'), path = require('path');
const APP = path.join(__dirname, '..', '..'), read = f => fs.readFileSync(path.join(APP, f), 'utf8'), b64 = f => fs.readFileSync(path.join(APP, f)).toString('base64');
const OUT = process.argv[2] || path.join(os.tmpdir(), 'knotera-fold.html');
// 4.x, not vendor/pdfjs's 5.x: from a file:// page 5.x cannot start its worker from the CDN and falls back to the main thread
const CDN = 'https://cdn.jsdelivr.net/npm/pdfjs-dist@4.10.38/';
const swap = (s, a, b) => { if (!s.includes(a)) throw new Error('bundle: not found: ' + a.slice(0, 60)); return s.replace(a, () => b); };
// an asset's <script> tag, with or without a ?v= cache-buster
const tag = (s, f) => { const m = s.match(new RegExp(`<script src="${f.replace(/[.\/]/g, '\\$&')}(?:\\?[^"]*)?"></script>`)); if (!m) throw new Error('bundle: not found: ' + f); return m[0]; };
let src = read('knotera.html');
const css = read('vendor/katex/katex.min.css')
  .replace(/,url\(fonts\/[^)]+\.(?:woff|ttf)\) format\("(?:woff|truetype)"\)/g, '')
  .replace(/url\(fonts\/([^)]+\.woff2)\)/g, (_, f) => `url(data:font/woff2;base64,${b64('vendor/katex/fonts/' + f)})`);
const js = read('vendor/katex/katex.min.js').replace(/<\/script/gi, '<\\/script');
// every page image, keyed by the path the page asks for
const imgs = [...[4, 5, 6, 7, 8, 9].map(n => `assets/knotera/pages/page-${n}.png`), ...[1, 2, 3, 4, 5].map(n => `assets/knotera/book/p-${n}.png`)];
const pages = Object.fromEntries(imgs.map(f => [f, 'data:image/png;base64,' + b64(f)]));
src = swap(src, '<link rel="stylesheet" href="vendor/katex/katex.min.css">', `<style>${css}</style>`);
// the logo icons, inlined
src = swap(src, '<link rel="icon" href="assets/knotera/brand/favicon.svg" type="image/svg+xml">', `<link rel="icon" href="data:image/svg+xml;base64,${b64('assets/knotera/brand/favicon.svg')}" type="image/svg+xml">`);
src = swap(src, '<link rel="icon" href="assets/knotera/brand/favicon-32.png" sizes="32x32" type="image/png">', `<link rel="icon" href="data:image/png;base64,${b64('assets/knotera/brand/favicon-32.png')}" sizes="32x32" type="image/png">`);
src = swap(src, '<link rel="apple-touch-icon" href="assets/knotera/brand/apple-touch-icon.png">', `<link rel="apple-touch-icon" href="data:image/png;base64,${b64('assets/knotera/brand/apple-touch-icon.png')}">`);
src = swap(src, '<script src="vendor/katex/katex.min.js"></script>', `<script>${js}</script>`);
// The sandbox host contains both HTML comment markers and script tags. Escape
// them so the browser cannot swallow the scripts that follow it in the bundle.
const inline = f => `<script>${read(f).replace(/<\/script/gi, '<\\/script').replace(/<!--/g, '\\x3c!--')}</script>`;
for (const f of ['vendor/markdown-it/markdown-it.min.js', 'assets/knotera/answer.js',
  'assets/knotera/viz/host.js', 'assets/knotera/question-follow.js', 'assets/knotera/selection.js',
  'assets/knotera/translation.js']) src = swap(src, tag(src, f), inline(f));
src = src.replace(/<link rel="stylesheet" href="(assets\/knotera\/(?:ink|selection)\.css)(?:\?[^"]*)?">/g,
  (_, file) => `<style>${read(file)}</style>`);
src = swap(src, tag(src, 'assets/knotera/data.js'), `<script>${read('assets/knotera/data.js')}\nwindow.PAGE_IMG = ${JSON.stringify(pages)};</script>`);
src = swap(src, tag(src, 'assets/knotera/book.js'), `<script>${read('assets/knotera/book.js')}</script>`);
src = swap(src, tag(src, 'assets/knotera/autocrop.js'), `<script>${read('assets/knotera/autocrop.js')}</script>`);
src = swap(src, tag(src, 'assets/knotera/live.js'), `<script>${read('assets/knotera/live.js')}</script>`);
// selection.js is inline here, so document.currentScript has no URL.
src = swap(src, "new URL('../../vendor/pdfjs/', document.currentScript.src).href", `'${CDN}legacy/build/'`);
src = swap(src, "const PDFJS = {lib: new URL('vendor/pdfjs/legacy/pdf.min.mjs', location.href).href, worker: new URL('vendor/pdfjs/legacy/pdf.worker.min.mjs', location.href).href, base: new URL('vendor/pdfjs/', location.href).href};",
  `const PDFJS = {lib: '${CDN}legacy/build/pdf.min.mjs', worker: '${CDN}legacy/build/pdf.worker.min.mjs', base: '${CDN}'};`);
fs.writeFileSync(OUT, src);
console.log(OUT, 'bytes', src.length, 'images', imgs.length);
