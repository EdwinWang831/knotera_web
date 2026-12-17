/* autocrop.js — finds a document's text block (版心) from its pages alone.
   It reads ink, not text, so born-digital and scanned pages go through the same steps:
   0. scanner dirt goes first: lone specks, and dark areas that run in from the edge of the sheet (binding shadows,
      black borders, full-bleed backgrounds);
   1. whatever sits at the same place on almost every page is the template (header rules, logos, colour bands);
   2. what is left splits into horizontal bands (lines, formulas, figures, boxes);
   3. a narrow band cut off from the rest near the top or bottom — at the same height on many pages, or small enough
      to be a page number — is a running head or folio;
   4. the rest is the body; a page whose body starts much lower than the others opens a chapter;
   5. if odd and even pages sit at different distances from the left edge, the margins mirror (a bound book), and
      odd and even pages each get their own box of the same width. Pages whose content goes far outside what most
      pages use (a cover, a full-page figure) are set aside and shown whole, so they do not stretch everyone's box.
   A text layer, when there is one, only names what was found (folio digits, running-head text). */
(() => {
  const median = a => { if (!a.length) return 0; const s = [...a].sort((x, y) => x - y), m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };

  // Ink mask of an image or canvas, drawn at a working width. The paper tone is the most common light tone;
  // ink is anything clearly darker than it, so tinted paper and light box fills are not ink.
  function inkOf(src, width = 560) {
    const sw = src.naturalWidth || src.width, sh = src.naturalHeight || src.height;
    const w = width, h = Math.round(width * sh / sw);
    const c = document.createElement('canvas'); c.width = w; c.height = h;
    const x = c.getContext('2d', {willReadFrequently: true});
    x.fillStyle = '#fff'; x.fillRect(0, 0, w, h); x.drawImage(src, 0, 0, w, h);
    const d = x.getImageData(0, 0, w, h).data, hist = new Uint32Array(256), luma = new Uint8Array(w * h);
    for (let i = 0, p = 0; p < luma.length; i += 4, p++) { const l = (d[i] * 299 + d[i + 1] * 587 + d[i + 2] * 114) / 1000 | 0; luma[p] = l; hist[l]++; }
    let paper = 255; for (let l = 255, best = 0; l >= 160; l--) if (hist[l] > best) { best = hist[l]; paper = l; }
    let pr = 0, pg = 0, pb = 0, k = 0;
    for (let i = 0, p = 0; p < luma.length && k < 4000; i += 4 * 7, p += 7) if (Math.abs(luma[p] - paper) <= 2) { pr += d[i]; pg += d[i + 1]; pb += d[i + 2]; k++; }
    const ink = new Uint8Array(w * h), dim = new Uint8Array(w * h), cut = paper - 50, shade = paper - 16;
    for (let p = 0; p < luma.length; p++) { ink[p] = luma[p] < cut ? 1 : 0; dim[p] = luma[p] < shade ? 1 : 0; }
    const paperCSS = k ? `rgb(${Math.round(pr / k)} ${Math.round(pg / k)} ${Math.round(pb / k)})` : '#fff';
    return {w, h, ink, dim, paperCSS};
  }

  // Bounding boxes of the connected pieces of a mask (after growing it by `grow` px so a striped logo is one piece).
  // Pieces smaller than `minPx` are cleared from the mask: a few pixels that different page numbers happen to share
  // are not template.
  function pieces(mask, w, h, grow = 3, minPx = 20) {
    const g = new Uint8Array(w * h);
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) if (mask[y * w + x])
      for (let yy = Math.max(0, y - grow); yy <= Math.min(h - 1, y + grow); yy++) for (let xx = Math.max(0, x - grow); xx <= Math.min(w - 1, x + grow); xx++) g[yy * w + xx] = 1;
    const seen = new Uint8Array(w * h), out = [];
    for (let s = 0; s < g.length; s++) {
      if (!g[s] || seen[s]) continue;
      let x0 = w, y0 = h, x1 = 0, y1 = 0, n = 0; const st = [s], own = []; seen[s] = 1;
      while (st.length) {
        const p = st.pop(), x = p % w, y = (p - x) / w; n += mask[p]; if (mask[p]) own.push(p);
        if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
        for (const q of [p - 1, p + 1, p - w, p + w]) if (q >= 0 && q < g.length && g[q] && !seen[q] && Math.abs((q % w) - x) <= 1) { seen[q] = 1; st.push(q); }
      }
      if (n >= minPx) out.push({x0: x0 + grow, y0: y0 + grow, x1: x1 - grow + 1, y1: y1 - grow + 1});
      else for (const p of own) mask[p] = 0;
    }
    return out;
  }

  // Lone specks: ink with fewer than two inked neighbours.
  function despeckle(ink, w, h) {
    const out = ink.slice();
    for (let y = 1; y < h - 1; y++) for (let x = 1; x < w - 1; x++) {
      const i = y * w + x; if (!ink[i]) continue;
      const k = ink[i - w - 1] + ink[i - w] + ink[i - w + 1] + ink[i - 1] + ink[i + 1] + ink[i + w - 1] + ink[i + w] + ink[i + w + 1];
      if (k < 2) out[i] = 0;
    }
    return out;
  }
  // Anything connected to the edge of the sheet through darker-than-paper pixels: binding shadows, black borders,
  // bleeds. The flood runs through the loose mask, so a shadow that fades out in speckles goes as one piece.
  // Content keeps a margin of clean paper, so it is never reached.
  function unedge(ink, dim, w, h) {
    const out = ink.slice(), seen = new Uint8Array(w * h), st = [];
    const seed = i => { if (!seen[i] && (dim ? dim[i] : ink[i])) { seen[i] = 1; out[i] = 0; st.push(i); } };
    for (let x = 0; x < w; x++) { seed(x); seed((h - 1) * w + x); }
    for (let y = 0; y < h; y++) { seed(y * w); seed(y * w + w - 1); }
    while (st.length) { const i = st.pop(), x = i % w; if (x > 0) seed(i - 1); if (x < w - 1) seed(i + 1); if (i >= w) seed(i - w); if (i < w * (h - 1)) seed(i + w); }
    return out;
  }

  // Horizontal bands of ink: lines of text, formulas, figures, box borders.
  function bandsOf(ink, w, h) {
    const gapMin = Math.max(2, Math.round(h * 0.004)), bands = [];
    // a band's left and right edges leave out its outermost 0.8% of ink, so JPEG noise or a stray speck in the margin
    // on the same rows does not widen it
    const trim = b => {
      const col = new Uint32Array(w);
      for (let y = b.y0; y < b.y1; y++) for (let x = b.x0; x < b.x1; x++) col[x] += ink[y * w + x];
      const cut = b.mass * 0.008; let s = 0, x0 = b.x0, x1 = b.x1;
      for (let x = b.x0; x < b.x1; x++) { s += col[x]; if (s > cut) { x0 = x; break; } }
      s = 0; for (let x = b.x1 - 1; x >= b.x0; x--) { s += col[x]; if (s > cut) { x1 = x + 1; break; } }
      return {...b, x0, x1};
    };
    let cur = null, gap = 0;
    for (let y = 0; y < h; y++) {
      let n = 0, x0 = w, x1 = -1;
      for (let x = 0; x < w; x++) if (ink[y * w + x]) { n++; if (x < x0) x0 = x; x1 = x; }
      if (n >= 1) {
        if (!cur) cur = {y0: y, y1: y + 1, x0, x1: x1 + 1, mass: n};
        else { cur.y1 = y + 1; cur.x0 = Math.min(cur.x0, x0); cur.x1 = Math.max(cur.x1, x1 + 1); cur.mass += n; }
        gap = 0;
      } else if (cur && ++gap >= gapMin) { bands.push(cur); cur = null; gap = 0; }
    }
    if (cur) bands.push(cur);
    return bands.filter(b => b.mass >= 4).map(trim);
  }

  // pages: [{n, w, h, ink}] — one entry per page, all drawn at the same working width.
  function measure(input, opts = {}) {
    const pages = input.map(p => ({...p, ink: despeckle(p.ink, p.w, p.h)}));
    const N = pages.length, W = pages[0].w, same = pages.every(p => p.w === W && p.h === pages[0].h);
    // 1. template: ink at the same pixel on at least 80% of the pages (needs four pages to be sure)
    let template = [], tmask = null;
    if (N >= 4 && same) {
      const H = pages[0].h, count = new Uint16Array(W * H), need = Math.ceil(N * 0.8);
      for (const p of pages) for (let i = 0; i < p.ink.length; i++) count[i] += p.ink[i];
      tmask = new Uint8Array(W * H); let any = 0;
      for (let i = 0; i < count.length; i++) if (count[i] >= need) { tmask[i] = 1; any++; }
      if (any) template = pieces(tmask, W, H, 3, Math.max(20, W * 0.05)).map(r => ({x: r.x0 / W, y: r.y0 / H, w: (r.x1 - r.x0) / W, h: (r.y1 - r.y0) / H}));
      else tmask = null;
    }
    // 2. bands, with the template taken out
    const per = pages.map(p => {
      let ink = p.ink;
      let dim = p.dim;
      if (tmask) { ink = p.ink.slice(); dim = p.dim?.slice(); for (let i = 0; i < ink.length; i++) if (tmask[i]) { ink[i] = 0; if (dim) dim[i] = 0; } }
      ink = unedge(ink, dim, p.w, p.h);   // the template is gone first, so a page number touching a colour band stays
      return {n: p.n, w: p.w, h: p.h, ink, bands: bandsOf(ink, p.w, p.h)};
    });
    const lineH = median(per.flatMap(p => p.bands.map(b => b.y1 - b.y0).filter(v => v < p.h * 0.06)));
    const lineGap = median(per.flatMap(p => p.bands.slice(1).map((b, i) => b.y0 - p.bands[i].y1)));
    // 3. running heads and folios. A running head repeats at one height and stands well clear of the text below it
    //    (more than a paragraph gap). A folio may stand alone, but then it is small and deep in the margin.
    const cand = {head: [], foot: []};
    // pieces of one mark (a page number whose middle matched the template) come back together first
    for (const p of per) {
      const B = p.bands, close = (a, b) => b.y0 - a.y1 < p.h * 0.012 && a.x0 < b.x1 && b.x0 < a.x1;
      const join = (a, b) => ({y0: Math.min(a.y0, b.y0), y1: Math.max(a.y1, b.y1), x0: Math.min(a.x0, b.x0), x1: Math.max(a.x1, b.x1), mass: a.mass + b.mass});
      while (B.length > 2 && B.at(-1).y0 >= p.h * 0.86 && B.at(-2).y0 >= p.h * 0.86 && close(B.at(-2), B.at(-1))) B.splice(-2, 2, join(B.at(-2), B.at(-1)));
      while (B.length > 2 && B[1].y1 <= p.h * 0.14 && close(B[0], B[1])) B.splice(0, 2, join(B[0], B[1]));
    }
    for (const p of per) {
      const B = p.bands; if (B.length < 2) continue;
      const top = B[0], bot = B.at(-1), short = b => b.y1 - b.y0 <= Math.max(2.5 * lineH, p.h * 0.04);
      if (top.y1 <= p.h * 0.14 && short(top)) cand.head.push({p, b: top, gap: (B[1].y0 - top.y1) / p.h, margin: top.y1 <= p.h * 0.105});
      if (bot.y0 >= p.h * 0.86 && short(bot)) cand.foot.push({p, b: bot, gap: (bot.y0 - B.at(-2).y1) / p.h, margin: bot.y0 >= p.h * 0.895});
    }
    const strong = Math.max(1.8 * lineGap / (per[0].h || 1), 0.012);
    const accept = list => list.filter(c => {
      const alike = list.filter(o => o.gap >= strong && Math.abs(o.b.y0 / o.p.h - c.b.y0 / c.p.h) < 0.012).length;
      const folio = c.margin && c.gap >= 0.01 && (c.b.x1 - c.b.x0) <= c.p.w * 0.12;
      return (c.margin && c.gap >= strong && alike >= Math.max(2, Math.ceil(N * 0.4))) || folio;
    });
    const heads = accept(cand.head), foots = accept(cand.foot);
    // 4. the body of each page, and pages that open a chapter: in a book whose pages carry running heads, a page
    //    without one whose text starts well below the others
    const body = {};
    for (const p of per) {
      const skip = new Set([...heads, ...foots].filter(c => c.p === p).map(c => c.b));
      const B = p.bands.filter(b => !skip.has(b)); if (!B.length) continue;
      body[p.n] = {x0: Math.min(...B.map(b => b.x0)) / p.w, x1: Math.max(...B.map(b => b.x1)) / p.w, y0: B[0].y0 / p.h, y1: B.at(-1).y1 / p.h, lines: B.length};
    }
    const ns = Object.keys(body).map(Number), top0 = median(ns.map(n => body[n].y0));
    const headed = new Set(heads.map(c => c.p.n));
    const openers = headed.size >= ns.length * 0.5 ? ns.filter(n => !headed.has(n) && body[n].y0 > top0 + 0.06) : [];
    // 5. pages far outside the common area are set aside (shown whole); then one box per parity when the margins mirror
    const mx0 = median(ns.map(n => body[n].x0)), mx1 = median(ns.map(n => body[n].x1));
    const special = ns.length >= 4 && pages[0].h > pages[0].w ? ns.filter(n => body[n].x0 < mx0 - 0.08 || body[n].x1 > mx1 + 0.08) : [];
    const kept = ns.filter(n => !special.includes(n)); if (kept.length) { ns.length = 0; ns.push(...kept); }
    const par = k => ns.filter(n => n % 2 === k);
    const med = (list, key) => median(list.map(n => body[n][key]));
    const odd = par(1), even = par(0);
    const shift0 = odd.length && even.length ? med(odd, 'x0') - med(even, 'x0') : 0, shift1 = odd.length && even.length ? med(odd, 'x1') - med(even, 'x1') : 0;
    // the shift has to stand out from how much pages of the same parity wander (a scanner's drift is not a binding)
    const wander = list => list.length > 1 ? Math.max(...list.map(n => body[n].x0)) - Math.min(...list.map(n => body[n].x0)) : 0;
    const noise = Math.max(0.005, 1.5 * Math.max(wander(odd), wander(even)));
    const mirrored = Math.abs(shift0) > noise && Math.abs(shift1) > noise && Math.sign(shift0) === Math.sign(shift1);
    const span = list => ({x0: Math.min(...list.map(n => body[n].x0)), x1: Math.max(...list.map(n => body[n].x1))});
    const all = span(ns), so = odd.length ? span(odd) : all, se = even.length ? span(even) : all;
    const width = mirrored ? Math.max(so.x1 - so.x0, se.x1 - se.x0) : all.x1 - all.x0;
    const tops = ns.filter(n => !openers.includes(n));
    let y0 = Math.min(...(tops.length ? tops : ns).map(n => body[n].y0)), y1 = Math.max(...ns.map(n => body[n].y1));
    const padX = 0.02, padY = 0.012;
    const headBottom = heads.length ? Math.max(...heads.map(c => c.b.y1 / c.p.h)) + 0.004 : 0;
    const footTop = foots.length ? Math.min(...foots.map(c => c.b.y0 / c.p.h)) - 0.004 : 1;
    y0 = Math.max(y0 - padY, headBottom, 0); y1 = Math.min(y1 + padY, footTop, 1);
    const box = x0 => { const x = Math.max(0, x0 - padX), w = Math.min(1 - x, width + 2 * padX); return [x, y0, w, y1 - y0].map(v => Math.round(v * 10000) / 10000); };
    const crop = {odd: box(mirrored ? so.x0 : all.x0), even: box(mirrored ? se.x0 : all.x0)};
    // two columns: a gutter near the middle that almost no text line crosses, on most pages
    let twoCol = 0, colPages = 0;
    for (const p of per) {
      const b = body[p.n]; if (!b || b.lines < 12) continue;
      colPages++;
      const y0 = Math.round(b.y0 * p.h), y1 = Math.round(b.y1 * p.h), hits = new Uint16Array(p.w); let rows = 0;
      for (let y = y0; y < y1; y++) { let any = 0; for (let x = 0; x < p.w; x++) if (p.ink[y * p.w + x]) { hits[x]++; any = 1; } rows += any; }
      const a = Math.round((b.x0 + (b.x1 - b.x0) * 0.3) * p.w), z = Math.round((b.x0 + (b.x1 - b.x0) * 0.7) * p.w);
      let run = 0, best = 0; for (let x = a; x < z; x++) { run = hits[x] <= rows * 0.06 ? run + 1 : 0; best = Math.max(best, run); }
      if (best >= p.w * 0.01) twoCol++;
    }
    const inside = ns.filter(n => { const c = n % 2 ? crop.odd : crop.even, b = body[n]; return b.x0 >= c[0] - 0.002 && b.x1 <= c[0] + c[2] + 0.002 && b.y0 >= c[1] - 0.002 && b.y1 <= c[1] + c[3] + 0.002; }).length;
    return {
      crop, mirrored, openers, template, special, twoColumn: colPages > 0 && twoCol >= Math.ceil(colPages * 0.5),
      heads: heads.map(c => ({n: c.p.n, y0: c.b.y0 / c.p.h, y1: c.b.y1 / c.p.h, x0: c.b.x0 / c.p.w, x1: c.b.x1 / c.p.w})),
      foots: foots.map(c => ({n: c.p.n, y0: c.b.y0 / c.p.h, y1: c.b.y1 / c.p.h, x0: c.b.x0 / c.p.w, x1: c.b.x1 / c.p.w})),
      body, fit: inside / Math.max(1, ns.length), magnify: 1 / crop.odd[2], pages: N,
      ...(opts.debug ? {debug: per.map(p => ({n: p.n, first: p.bands.slice(0, 3), last: p.bands.slice(-3), h: p.h, w: p.w})), lineH, lineGap, strong} : {}),
    };
  }

  // With a text layer: the words inside the detected running-head and folio bands.
  // items: {n: [{s, x, y, w, h}]} in page fractions. Returns {folio: {n: '12'}, running: {n: '第一章 …'}, where: {n: 'head' | 'foot'}}.
  function name(result, items) {
    const folio = {}, running = {}, where = {};
    for (const band of [...result.heads.map(b => ({...b, at: 'head'})), ...result.foots.map(b => ({...b, at: 'foot'}))]) {
      const hit = (items[band.n] || []).filter(it => it.y + it.h / 2 >= band.y0 - 0.004 && it.y + it.h / 2 <= band.y1 + 0.004).sort((a, b) => a.x - b.x);
      const words = hit.map(it => it.s.trim()).filter(Boolean), isNum = s => /^(\d+|[ivxlcdm]+)$/i.test(s);
      const num = [words[0], words.at(-1)].find(s => s && isNum(s));   // a folio stands at one end, not inside the words
      if (num) { folio[band.n] = num; where[band.n] = band.at; }
      const rest = words.filter(s => s !== num).join(' ').replace(/\s+/g, ' ').trim();
      if (rest) running[band.n] = rest;
    }
    return {folio, running, where};
  }

  window.Autocrop = {inkOf, measure, name};
})();
