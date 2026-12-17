/* knotera visualisation kit: what a visualisation program is written against.
 *
 * A program gets one object, K, and builds its page from top to bottom: controls (slider, choice, toggle, steps,
 * draggable points, a theorem whose conditions are switches), views (a plane, a 3D space, a diagram of statements) and
 * notes. Every view and every note given as a function is drawn again whenever a control changes, so a program only
 * says what the picture is for the current values — it never updates anything by hand.
 *
 *   const n = K.slider('$n$', {min: 1, max: 40, step: 1, value: 5});
 *   K.plane({x: [0, 1], y: [0, 1.1]}, p => { p.fn(x => x ** n.value, {color: 'blue'}); });
 *   K.note(() => `$\\sup |f_n - f| = ${K.fmt(1)}$`);
 *
 * It draws in knotera's colours and theme and typesets $…$ with KaTeX when it is loaded. In knotera it runs inside a
 * sandboxed frame (see host.js); the same file renders the samples on an ordinary page.
 */
(function () {
  'use strict';

  const PALETTE = {
    light: {ink: '#1a1b1f', ink2: '#3b3d44', muted: '#6c6f78', faint: '#a4a6ad', grid: 'rgba(26,27,31,.07)',
            axis: 'rgba(26,27,31,.42)', paper: '#fbfaf7', soft: '#f1efe9', accent: '#b8741f', red: '#c4472f',
            blue: '#2f5fa7', green: '#2e7d4f', purple: '#6a4bc4', orange: '#d0782a'},
    dark: {ink: '#ebe4d8', ink2: '#cac2b4', muted: '#968d80', faint: '#625b52', grid: 'rgba(255,238,214,.07)',
           axis: 'rgba(255,238,214,.42)', paper: '#211f1c', soft: '#2a2723', accent: '#dcb577', red: '#ee957f',
           blue: '#8fb3ea', green: '#8fd0a6', purple: '#c3aef0', orange: '#f0a868'},
  };
  const SVG = 'http://www.w3.org/2000/svg';

  const CSS = `
.kv{--ink:#1a1b1f;font:14px/1.6 "Geist","Noto Sans SC",-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;color:var(--ink);display:flex;flex-direction:column;gap:10px}
.kv *{box-sizing:border-box}
.kv-row{display:flex;flex-wrap:wrap;gap:8px 18px;align-items:center}
.kv-ctl{display:flex;align-items:center;gap:8px;min-width:0;font-size:13px}
.kv-ctl .kv-lab{color:var(--ink2);white-space:nowrap}
.kv-ctl input[type=range]{width:150px;accent-color:var(--accent);margin:0}
.kv-val{font-variant-numeric:tabular-nums;color:var(--ink);min-width:3.2em}
.kv-btn{appearance:none;border:1px solid var(--line);background:var(--paper);color:var(--ink);border-radius:999px;font:inherit;font-size:12px;line-height:1;padding:5px 10px;cursor:pointer}
.kv-btn:hover{border-color:var(--accent)}
.kv-btn[aria-pressed=true]{background:var(--accent);border-color:var(--accent);color:var(--paper)}
.kv-btn:disabled{opacity:.4;cursor:default}
.kv-seg{display:inline-flex;gap:4px;flex-wrap:wrap}
.kv-step{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.kv-step .kv-cap{flex:1 1 220px;color:var(--ink2)}
.kv-view{position:relative;width:100%;border-radius:10px;background:var(--paper);box-shadow:inset 0 0 0 1px var(--line);overflow:hidden;touch-action:pan-y}
.kv-view svg,.kv-view canvas{display:block;width:100%}
.kv-view.kv-drag{touch-action:none}
.kv-view.kv-turn{touch-action:pan-y;cursor:grab}
.kv-lbl{position:absolute;white-space:nowrap;pointer-events:none;font-size:13px;line-height:1.2;transform:translate(-50%,-50%)}
.kv-hit{cursor:grab}
.kv-hit:active{cursor:grabbing}
.kv-note{color:var(--ink2)}
.kv-note p{margin:0 0 .4em}
.kv-note p:last-child{margin:0}
.kv-err{border-radius:8px;padding:8px 10px;font-size:13px;color:var(--red);background:color-mix(in srgb,var(--red) 10%,transparent)}
.kv-node{position:absolute;padding:6px 10px;border-radius:9px;background:var(--soft);box-shadow:inset 0 0 0 1px var(--line);font-size:13px;line-height:1.35;text-align:center;cursor:pointer;max-width:200px;white-space:normal}
.kv-node.on{box-shadow:inset 0 0 0 2px var(--accent)}
.kv-detail{min-height:1.6em;color:var(--ink2);font-size:13px}
.kv-edge{cursor:pointer}
.kv-thm{display:flex;flex-direction:column;gap:6px;padding:10px 12px;border-radius:10px;background:var(--soft);box-shadow:inset 0 0 0 1px var(--line)}
.kv-thm-line{display:flex;align-items:baseline;gap:8px}
.kv-thm-k{flex:none;width:1.2em;color:var(--muted);font-size:13px}
.kv-thm-list{display:flex;flex-wrap:wrap;align-items:center;gap:6px 8px;flex:1 1 0;min-width:0}
.kv-cond{appearance:none;border:1px solid var(--line);background:var(--paper);color:var(--ink);border-radius:8px;font:inherit;font-size:13px;line-height:1.45;padding:4px 9px;cursor:pointer;text-align:left}
.kv-cond:hover{border-color:var(--accent)}
.kv-cond .kv-mark{margin-right:6px;font-weight:600;color:var(--green)}
.kv-cond[aria-pressed=false]{border-color:var(--red);background:color-mix(in srgb,var(--red) 9%,var(--paper))}
.kv-cond[aria-pressed=false] .kv-mark{color:var(--red)}
.kv-cond.kv-struck .kv-txt{text-decoration:line-through;opacity:.75}
.kv-thm-c{color:var(--ink)}
.kv-thm-s{font-size:13px;font-weight:600}
.kv-thm-s.kv-yes{color:var(--green)}
.kv-thm-s.kv-no{color:var(--red)}
.kv-thm-hint{padding-left:calc(1.2em + 8px);font-size:12px;color:var(--muted)}
.kv math{font-size:1.08em}
`;

  // ---------- text ----------
  const esc = s => String(s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));

  function makeTex(mode) {
    const cache = new Map();
    return (src, display) => {
      const key = (display ? 'D' : 'I') + src;
      if (cache.has(key)) return cache.get(key);
      let out;
      try {
        out = window.katex ? window.katex.renderToString(src, {displayMode: !!display, throwOnError: false, strict: 'ignore',
          trust: false, maxSize: 20, maxExpand: 1000, output: mode}) : esc(src);
      } catch (_) { out = esc(src); }
      if (cache.size > 800) cache.clear();
      cache.set(key, out);
      return out;
    };
  }

  /* $…$ and $$…$$ as maths, **…** bold, blank lines as paragraphs, other line breaks kept. */
  function rich(text, tex) {
    const parts = String(text ?? '').split(/(\$\$[\s\S]+?\$\$|\$(?:\\\$|[^$\n])+?\$)/);
    let html = '';
    for (const part of parts) {
      if (part.startsWith('$$') && part.endsWith('$$') && part.length > 4) html += tex(part.slice(2, -2), true);
      else if (part.startsWith('$') && part.endsWith('$') && part.length > 2) html += tex(part.slice(1, -1), false);
      else html += esc(part).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>').replace(/\n{2,}/g, '</p><p>').replace(/\n/g, '<br>');
    }
    return '<p>' + html + '</p>';
  }

  // ---------- numbers ----------
  function fmt(x, digits = 3) {
    if (typeof x !== 'number') return String(x);
    if (Number.isNaN(x)) return '—';
    if (!Number.isFinite(x)) return x > 0 ? '∞' : '−∞';
    const a = Math.abs(x);
    let s = a !== 0 && (a >= 1e6 || a < Math.pow(10, -digits)) ? x.toExponential(Math.max(1, digits - 1))
      : String(Number(x.toFixed(digits)));
    if (s === '-0') s = '0';
    return s.replace('-', '−');
  }
  function niceTicks(lo, hi, count) {
    const span = hi - lo;
    if (!(span > 0)) return [lo];
    const raw = span / Math.max(1, count), mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= raw) || 10 * mag;
    const out = [];
    for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + step * 1e-9; v += step) out.push(Math.abs(v) < step * 1e-9 ? 0 : v);
    return out;
  }
  const maths = {
    range(a, b, step = 1) { const out = []; for (let v = a; step > 0 ? v <= b + 1e-12 : v >= b - 1e-12; v += step) out.push(v); return out; },
    linspace(a, b, n = 100) { return Array.from({length: n}, (_, i) => a + (b - a) * (n === 1 ? 0 : i / (n - 1))); },
    sum(f, a, b) { let s = 0; for (let k = a; k <= b; k++) s += f(k); return s; },
    clamp(x, lo, hi) { return Math.min(hi, Math.max(lo, x)); },
    lerp(a, b, t) { return a + (b - a) * t; },
    deriv(f, x, h = 1e-5) { return (f(x + h) - f(x - h)) / (2 * h); },
    integrate(f, a, b, n = 200) {
      n += n % 2; const h = (b - a) / n; let s = f(a) + f(b);
      for (let i = 1; i < n; i++) s += f(a + i * h) * (i % 2 ? 4 : 2);
      return s * h / 3;
    },
    root(f, a, b, tol = 1e-10) {
      let fa = f(a), fb = f(b);
      if (fa === 0) return a; if (fb === 0) return b;
      if (fa * fb > 0) return NaN;
      for (let i = 0; i < 200 && b - a > tol; i++) { const m = (a + b) / 2, fm = f(m); if (fa * fm <= 0) { b = m; fb = fm; } else { a = m; fa = fm; } }
      return (a + b) / 2;
    },
    roots(f, a, b, n = 400) {
      const out = []; let x0 = a, y0 = f(a);
      for (let i = 1; i <= n; i++) {
        const x1 = a + (b - a) * i / n, y1 = f(x1);
        if (Number.isFinite(y0) && Number.isFinite(y1) && (y0 === 0 || y0 * y1 < 0)) {
          const r = y0 === 0 ? x0 : maths.root(f, x0, x1);
          if (!out.length || Math.abs(r - out[out.length - 1]) > (b - a) * 1e-6) out.push(r);
        }
        x0 = x1; y0 = y1;
      }
      return out;
    },
    /* Runge–Kutta for y' = f(x, y) from (x0, y0) to x1; y may be a number or an array. Returns [[x, y], …]. */
    ode(f, x0, y0, x1, n = 200) {
      const vec = Array.isArray(y0), add = (y, k, s) => vec ? y.map((v, i) => v + k[i] * s) : y + k * s;
      const h = (x1 - x0) / n, out = [[x0, y0]];
      let x = x0, y = y0;
      for (let i = 0; i < n; i++) {
        const k1 = f(x, y), k2 = f(x + h / 2, add(y, k1, h / 2)), k3 = f(x + h / 2, add(y, k2, h / 2)), k4 = f(x + h, add(y, k3, h));
        y = vec ? y.map((v, j) => v + h / 6 * (k1[j] + 2 * k2[j] + 2 * k3[j] + k4[j])) : y + h / 6 * (k1 + 2 * k2 + 2 * k3 + k4);
        x += h; out.push([x, y]);
      }
      return out;
    },
  };

  /* Labels positioned by a picture can run past its edge on a narrow screen: pull them back in. */
  function keepInside(view, layer) {
    const box = view.getBoundingClientRect();
    for (const l of layer.children) {
      const r = l.getBoundingClientRect();
      const dx = r.right > box.right - 4 ? box.right - 4 - r.right : r.left < box.left + 4 ? box.left + 4 - r.left : 0;
      if (dx) l.style.marginLeft = dx + 'px';
    }
  }

  // ---------- the kit ----------
  function create(root, options = {}) {
    const tex = makeTex(options.math || 'mathml');   // MathML: no fonts or stylesheet to load
    let theme = options.theme === 'dark' ? 'dark' : 'light', C = PALETTE[theme];
    const views = [], live = [];
    let scheduled = false, row = null;
    const onError = options.onError || (() => {});

    if (!document.getElementById('kv-style')) {
      const style = document.createElement('style'); style.id = 'kv-style'; style.textContent = CSS;
      document.head.appendChild(style);
    }
    root.classList.add('kv');
    function paint() {
      for (const [k, v] of Object.entries(C)) root.style.setProperty('--' + k, v);
      root.style.setProperty('--line', theme === 'dark' ? 'rgba(255,238,214,.12)' : 'rgba(26,27,31,.12)');
    }
    paint();
    const color = c => C[c] || c || C.ink;

    function render() {
      scheduled = false;
      for (const item of live) {
        try { item.render(); } catch (e) { item.fail(e); }
      }
    }
    function changed() { if (!scheduled) { scheduled = true; requestAnimationFrame(render); } }
    function place(el, control) {
      if (control) {
        if (!row || row !== root.lastElementChild) { row = document.createElement('div'); row.className = 'kv-row'; root.appendChild(row); }
        row.appendChild(el);
      } else root.appendChild(el);
      return el;
    }
    function errorBox(el, e) {
      let box = el.querySelector(':scope > .kv-err');
      if (!box) { box = document.createElement('div'); box.className = 'kv-err'; el.appendChild(box); }
      box.textContent = '这一部分没能画出来：' + (e && e.message || e);
      onError(String(e && e.message || e));
    }
    function state(value) { return {value}; }

    const K = {fmt, ...maths, colors: () => ({...C}), get theme() { return theme; }};

    K.setTheme = name => { theme = name === 'dark' ? 'dark' : 'light'; C = PALETTE[theme]; paint(); changed(); };

    // ----- controls -----
    K.slider = (label, o = {}) => {
      const min = o.min ?? 0, max = o.max ?? 1, step = o.step ?? (max - min) / 100;
      const s = state(o.value ?? min), el = document.createElement('label');
      el.className = 'kv-ctl';
      el.innerHTML = `<span class="kv-lab">${rich(label, tex).slice(3, -4)}</span><input type="range"><span class="kv-val"></span>`;
      const input = el.querySelector('input'), out = el.querySelector('.kv-val');
      Object.assign(input, {min, max, step, value: s.value});
      const show = () => { out.textContent = o.format ? o.format(s.value) : fmt(s.value, o.digits ?? 3); };
      input.addEventListener('input', () => { s.value = +input.value; stop(); show(); changed(); });
      let timer = null, button = null;
      function stop() { if (timer) { cancelAnimationFrame(timer); timer = null; button.setAttribute('aria-pressed', 'false'); button.textContent = '▶'; } }
      if (o.play) {
        button = document.createElement('button'); button.type = 'button'; button.className = 'kv-btn'; button.textContent = '▶';
        button.setAttribute('aria-label', '播放'); button.setAttribute('aria-pressed', 'false');
        const seconds = o.seconds ?? 4;
        button.addEventListener('click', () => {
          if (timer) return stop();
          if (s.value >= max) s.value = min;
          let last = performance.now(), pos = s.value;   // a whole-step slider still moves smoothly underneath
          button.setAttribute('aria-pressed', 'true'); button.textContent = '❚❚';
          const tick = now => {
            const dt = Math.min(.1, (now - last) / 1000); last = now;
            pos = Math.min(max, pos + (max - min) * dt / seconds);
            s.value = pos; input.value = s.value;
            show(); changed();
            if (pos >= max) { timer = null; button.setAttribute('aria-pressed', 'false'); button.textContent = '▶'; return; }
            timer = requestAnimationFrame(tick);
          };
          timer = requestAnimationFrame(tick);
        });
        el.appendChild(button);
      }
      // a discrete slider reports whole steps even while playing
      if (step >= 1) Object.defineProperty(s, 'value', {get() { return this._v; }, set(v) { this._v = Math.round((v - min) / step) * step + min; }, configurable: true});
      s.value = o.value ?? min;
      input.value = s.value; show();
      s.set = v => { stop(); s.value = v; input.value = s.value; show(); changed(); };
      place(el, true);
      return s;
    };

    K.choice = (label, options, value) => {
      const opts = options.map(o => typeof o === 'object' ? o : {label: String(o), value: o});
      const s = state(value ?? opts[0].value), el = document.createElement('div');
      el.className = 'kv-ctl';
      el.innerHTML = (label ? `<span class="kv-lab">${rich(label, tex).slice(3, -4)}</span>` : '') + '<span class="kv-seg"></span>';
      const seg = el.querySelector('.kv-seg');
      const buttons = opts.map(o => {
        const b = document.createElement('button'); b.type = 'button'; b.className = 'kv-btn';
        b.innerHTML = rich(o.label, tex).slice(3, -4);
        b.addEventListener('click', () => { s.value = o.value; sync(); changed(); });
        seg.appendChild(b); return [b, o];
      });
      const sync = () => buttons.forEach(([b, o]) => b.setAttribute('aria-pressed', String(o.value === s.value)));
      sync();
      s.set = v => { s.value = v; sync(); changed(); };
      place(el, true);
      return s;
    };

    K.toggle = (label, value = false) => {
      const s = state(!!value), b = document.createElement('button');
      b.type = 'button'; b.className = 'kv-btn'; b.innerHTML = rich(label, tex).slice(3, -4);
      const sync = () => b.setAttribute('aria-pressed', String(s.value));
      b.addEventListener('click', () => { s.value = !s.value; sync(); changed(); });
      sync();
      s.set = v => { s.value = !!v; sync(); changed(); };
      place(b, true);
      return s;
    };

    /* A sequence of stages — a proof or a construction — with its caption; value is the stage's index. */
    K.steps = (captions, o = {}) => {
      const s = state(o.value ?? 0), el = document.createElement('div');
      el.className = 'kv-step';
      el.innerHTML = '<button type="button" class="kv-btn" data-k="prev" aria-label="上一步">◀</button><span class="kv-val"></span>' +
        '<button type="button" class="kv-btn" data-k="next" aria-label="下一步">▶</button><span class="kv-cap"></span>';
      const [prev, next] = el.querySelectorAll('button'), at = el.querySelector('.kv-val'), cap = el.querySelector('.kv-cap');
      const sync = () => {
        at.textContent = `${s.value + 1} / ${captions.length}`;
        cap.innerHTML = rich(captions[s.value] ?? '', tex).slice(3, -4);
        prev.disabled = s.value <= 0; next.disabled = s.value >= captions.length - 1;
      };
      prev.addEventListener('click', () => { s.value = Math.max(0, s.value - 1); sync(); changed(); });
      next.addEventListener('click', () => { s.value = Math.min(captions.length - 1, s.value + 1); sync(); changed(); });
      sync();
      s.set = v => { s.value = Math.max(0, Math.min(captions.length - 1, v)); sync(); changed(); };
      root.appendChild(el); row = null;
      return s;
    };

    /* A theorem whose conditions are switches — given: [{id, label, off, breaks}], then: the conclusion. One condition
       is switched off at a time, so that each counterexample answers for exactly one of them: in its place the switch
       shows `off` (what the counterexample has instead; without it, the label struck through) and the conclusion says
       what the counterexample breaks. value is the id of the condition switched off, or null while all of them hold. */
    K.theorem = (o = {}) => {
      const given = (o.given || []).map((g, i) => typeof g === 'object' ? {...g, id: g.id ?? String(i)} : {id: String(i), label: String(g)});
      const s = state(given.some(g => g.id === o.value) ? o.value : null), el = document.createElement('div');
      el.className = 'kv-thm';
      el.innerHTML = '<div class="kv-thm-line"><span class="kv-thm-k">若</span><span class="kv-thm-list"></span></div>' +
        '<div class="kv-thm-line"><span class="kv-thm-k">则</span><span class="kv-thm-list"></span></div><div class="kv-thm-hint"></div>';
      const [list, then] = el.querySelectorAll('.kv-thm-list'), hint = el.querySelector('.kv-thm-hint');
      const inline = text => rich(text, tex).slice(3, -4);
      const chips = given.map(g => {
        const b = document.createElement('button'); b.type = 'button'; b.className = 'kv-cond';
        b.addEventListener('click', () => { s.value = s.value === g.id ? null : g.id; sync(); changed(); });
        list.appendChild(b); return [b, g];
      });
      function sync() {
        for (const [b, g] of chips) {
          const on = s.value !== g.id;
          b.setAttribute('aria-pressed', String(on));
          b.title = on ? '去掉这个条件' : '恢复这个条件';
          b.classList.toggle('kv-struck', !on && g.off == null);
          b.innerHTML = `<span class="kv-mark">${on ? '✓' : '✗'}</span><span class="kv-txt">${inline(on || g.off == null ? g.label : g.off)}</span>`;
        }
        const off = given.find(g => g.id === s.value);
        then.innerHTML = `<span class="kv-thm-c">${inline(o.then ?? '')}</span>` + (off
          ? `<span class="kv-thm-s kv-no">✗ ${inline(off.breaks ?? '这个反例里不成立')}</span>`
          : `<span class="kv-thm-s kv-yes">✓ 条件都满足，结论成立</span>`);
        hint.textContent = off ? '再点一次这个条件，把它恢复。' : '点一个条件，把它去掉，看下面的反例。';
      }
      sync();
      s.set = v => { s.value = given.some(g => g.id === v) ? v : null; sync(); changed(); };
      root.appendChild(el); row = null;
      return s;
    };

    /* A point the reader can drag in a plane (p.handle) — state with x and y. */
    K.point = (x, y) => ({x, y, value: [x, y]});

    K.note = text => {
      const el = document.createElement('div');
      el.className = 'kv-note';
      const item = {render() { const html = rich(typeof text === 'function' ? text() : text, tex); if (html !== item.last) { el.innerHTML = html; item.last = html; } },
                    fail(e) { errorBox(el, e); }};
      place(el, false); row = null;
      live.push(item);
      try { item.render(); } catch (e) { item.fail(e); }
      return el;
    };

    // ----- plane -----
    K.plane = (o, draw) => {
      const el = document.createElement('div');
      el.className = 'kv-view';
      el.innerHTML = '<svg xmlns="http://www.w3.org/2000/svg" role="img"></svg>';
      const svg = el.firstChild, labels = document.createElement('div');
      el.appendChild(labels);
      place(el, false); row = null;
      let handles = [], drag = null, frame = null;

      function geometry() {
        const width = Math.max(240, el.clientWidth || 600);
        let [x0, x1] = o.x || [-5, 5], [y0, y1] = o.y || [-5, 5];
        const axes = o.axes ?? true, pad = {l: axes ? 38 : 10, r: 12, t: 10, b: axes ? 26 : 10};
        let height = o.height;
        if (!height) {
          if (o.equal) height = (width - pad.l - pad.r) * (y1 - y0) / (x1 - x0) + pad.t + pad.b;
          else height = width * .58;
          height = Math.max(180, Math.min(460, height));
        }
        if (o.equal) {   // the same unit on both axes: widen whichever range is short
          const w = width - pad.l - pad.r, h = height - pad.t - pad.b, ux = (x1 - x0) / w, uy = (y1 - y0) / h;
          if (ux > uy) { const m = (y0 + y1) / 2, half = ux * h / 2; y0 = m - half; y1 = m + half; }
          else { const m = (x0 + x1) / 2, half = uy * w / 2; x0 = m - half; x1 = m + half; }
        }
        const sx = x => pad.l + (x - x0) / (x1 - x0) * (width - pad.l - pad.r);
        const sy = y => pad.t + (1 - (y - y0) / (y1 - y0)) * (height - pad.t - pad.b);
        const ix = px => x0 + (px - pad.l) / (width - pad.l - pad.r) * (x1 - x0);
        const iy = py => y0 + (1 - (py - pad.t) / (height - pad.t - pad.b)) * (y1 - y0);
        return {width, height, x0, x1, y0, y1, pad, sx, sy, ix, iy, axes};
      }

      function render() {
        const g = frame = geometry(), {width, height, x0, x1, y0, y1, pad, sx, sy} = g;
        const out = [], lbl = [], grips = [];
        handles = [];
        const clipId = 'kvc' + Math.random().toString(36).slice(2, 8);
        const stroke = (s = {}) => `stroke="${color(s.color)}" stroke-width="${s.width ?? 2}" fill="none" stroke-linecap="round" stroke-linejoin="round"` +
          (s.dash ? ` stroke-dasharray="${s.dash === true ? '6 5' : s.dash}"` : '') + (s.opacity != null ? ` stroke-opacity="${s.opacity}"` : '');
        const fill = (s = {}) => `fill="${color(s.color || 'accent')}" fill-opacity="${s.opacity ?? .16}"` +
          (s.stroke ? ` stroke="${color(s.stroke)}" stroke-width="${s.strokeWidth ?? 1}"` : ' stroke="none"');
        const ylim = [y0 - (y1 - y0) * 3, y1 + (y1 - y0) * 3];
        const pt = (x, y) => `${sx(x).toFixed(2)},${sy(Math.max(ylim[0], Math.min(ylim[1], y))).toFixed(2)}`;
        const label = (x, y, text, s = {}) => lbl.push({x: sx(x) + (s.dx ?? 0), y: sy(y) + (s.dy ?? 0), text, color: s.color, anchor: s.anchor, size: s.size});

        // grid, axes, ticks
        if (o.grid ?? true) {
          for (const v of niceTicks(x0, x1, width / 70)) out.push(`<line x1="${sx(v)}" x2="${sx(v)}" y1="${pad.t}" y2="${height - pad.b}" stroke="${C.grid}"/>`);
          for (const v of niceTicks(y0, y1, height / 55)) out.push(`<line x1="${pad.l}" x2="${width - pad.r}" y1="${sy(v)}" y2="${sy(v)}" stroke="${C.grid}"/>`);
        }
        if (g.axes) {
          const ax = y0 <= 0 && y1 >= 0 ? sy(0) : height - pad.b, ay = x0 <= 0 && x1 >= 0 ? sx(0) : pad.l;
          out.push(`<line x1="${pad.l}" x2="${width - pad.r}" y1="${ax}" y2="${ax}" stroke="${C.axis}"/>`);
          if (g.axes !== 'x') out.push(`<line x1="${ay}" x2="${ay}" y1="${pad.t}" y2="${height - pad.b}" stroke="${C.axis}"/>`);
          const tick = (list, auto) => list || auto.map(v => [v, fmt(v, 3)]);
          for (const [v, t] of tick(o.xticks, niceTicks(x0, x1, width / 70)))
            if (v >= x0 && v <= x1) lbl.push({x: sx(v), y: height - pad.b + 13, text: t, color: 'muted', size: 11, plain: !o.xticks});
          if (g.axes !== 'x') for (const [v, t] of tick(o.yticks, niceTicks(y0, y1, height / 55)))
            if (v >= y0 && v <= y1) lbl.push({x: pad.l - 6, y: sy(v), text: t, color: 'muted', size: 11, anchor: 'right', plain: !o.yticks});
          // under the axis's right end (above it when the axis is the bottom edge, where the tick labels are)
          if (o.xlabel) lbl.push({x: width - pad.r - 4, y: ax < height - pad.b - 1 ? ax + 12 : ax - 10, text: o.xlabel, color: 'muted', anchor: 'right'});
          if (o.ylabel && g.axes !== 'x') lbl.push({x: ay + 8, y: pad.t + 8, text: o.ylabel, color: 'muted', anchor: 'left'});
        }
        out.push(`<g clip-path="url(#${clipId})">`);

        function samples(f, a, b, n) {
          const pts = [], segs = [];
          let failure = null;
          for (let i = 0; i <= n; i++) {
            const x = a + (b - a) * i / n; let y;
            try { y = f(x); } catch (e) { y = NaN; failure = failure || e; }
            pts.push([x, y]);
          }
          // undefined at some points is normal (1/x at 0); failing everywhere is a mistake in the program
          if (failure && !pts.some(([, y]) => Number.isFinite(y))) throw failure;
          let cur = [];
          for (let i = 0; i < pts.length; i++) {
            const [x, y] = pts[i];
            if (!Number.isFinite(y)) { if (cur.length > 1) segs.push(cur); cur = []; continue; }
            if (cur.length) {   // a jump: two neighbours far apart compared with the view
              const py = cur[cur.length - 1][1];
              if (Math.abs(y - py) > (y1 - y0) * 1.5 && (Math.abs(y) > y1 - y0 || Math.abs(py) > y1 - y0 || Math.sign(y) !== Math.sign(py))) {
                if (cur.length > 1) segs.push(cur); cur = [];
              }
            }
            cur.push([x, y]);
          }
          if (cur.length > 1) segs.push(cur);
          return segs;
        }
        const p = {
          x: [x0, x1], y: [y0, y1],
          fn(f, s = {}) {
            const [a, b] = s.domain || [x0, x1];
            for (const seg of samples(f, a, b, s.samples || Math.round(width * 1.2)))
              out.push(`<polyline points="${seg.map(([x, y]) => pt(x, y)).join(' ')}" ${stroke(s)}/>`);
            if (s.label) { const at = s.labelAt ?? (a + (b - a) * .85); let y; try { y = f(at); } catch (_) { y = NaN; } if (Number.isFinite(y)) label(at, y, s.label, {color: s.color, dy: -12, ...s.labelStyle}); }
          },
          curve(f, [t0, t1], s = {}) {
            const n = s.samples || 400, pts = [];
            for (let i = 0; i <= n; i++) { const v = f(t0 + (t1 - t0) * i / n); if (v && Number.isFinite(v[0]) && Number.isFinite(v[1])) pts.push(pt(v[0], v[1])); }
            if (pts.length > 1) out.push(`<polyline points="${pts.join(' ')}" ${stroke(s)}/>`);
          },
          path(points, s = {}) {
            const pts = points.filter(v => Number.isFinite(v[0]) && Number.isFinite(v[1])).map(v => pt(v[0], v[1]));
            if (pts.length < 2) return;
            if (s.fill) out.push(`<polygon points="${pts.join(' ')}" ${fill({color: s.fill, opacity: s.fillOpacity})}/>`);
            out.push(`<${s.close ? 'polygon' : 'polyline'} points="${pts.join(' ')}" ${stroke(s)}/>`);
          },
          polygon(points, s = {}) {
            const pts = points.filter(v => Number.isFinite(v[0]) && Number.isFinite(v[1])).map(v => pt(v[0], v[1]));
            if (pts.length > 2) out.push(`<polygon points="${pts.join(' ')}" ${fill(s)}/>`);
          },
          area(f, g, s = {}) {
            const [a, b] = s.domain || [x0, x1], n = s.samples || Math.round(width * .6);
            const top = [], bottom = [], val = (h, x) => typeof h === 'function' ? h(x) : h;
            for (let i = 0; i <= n; i++) {
              const x = a + (b - a) * i / n, yf = val(f, x), yg = val(g ?? 0, x);
              if (Number.isFinite(yf) && Number.isFinite(yg)) { top.push(pt(x, yf)); bottom.push(pt(x, yg)); }
            }
            if (top.length > 1) out.push(`<polygon points="${top.concat(bottom.reverse()).join(' ')}" ${fill(s)}/>`);
          },
          rect(x, y, w, h, s = {}) { p.polygon([[x, y], [x + w, y], [x + w, y + h], [x, y + h]], s); if (s.stroke) p.path([[x, y], [x + w, y], [x + w, y + h], [x, y + h]], {close: true, color: s.stroke, width: s.strokeWidth ?? 1}); },
          hband(a, b, s = {}) { p.polygon([[x0 - (x1 - x0), a], [x1 + (x1 - x0), a], [x1 + (x1 - x0), b], [x0 - (x1 - x0), b]], s); },
          vband(a, b, s = {}) { p.polygon([[a, y0 - (y1 - y0)], [b, y0 - (y1 - y0)], [b, y1 + (y1 - y0)], [a, y1 + (y1 - y0)]], s); },
          hline(y, s = {}) { out.push(`<line x1="${pad.l}" x2="${width - pad.r}" y1="${sy(y)}" y2="${sy(y)}" ${stroke({width: 1.4, ...s})}/>`); if (s.label) label(x1, y, s.label, {anchor: 'right', dy: -10, dx: -4, color: s.color}); },
          vline(x, s = {}) { out.push(`<line x1="${sx(x)}" x2="${sx(x)}" y1="${pad.t}" y2="${height - pad.b}" ${stroke({width: 1.4, ...s})}/>`); if (s.label) label(x, y1, s.label, {dy: 10, dx: 6, anchor: 'left', color: s.color}); },
          segment(a, b, s = {}) { out.push(`<polyline points="${pt(a[0], a[1])} ${pt(b[0], b[1])}" ${stroke(s)}/>`); },
          line(a, b, s = {}) {   // the whole line through a and b
            const dx = b[0] - a[0], dy = b[1] - a[1], big = 4 * Math.max(x1 - x0, y1 - y0) / (Math.hypot(dx, dy) || 1);
            p.segment([a[0] - dx * big, a[1] - dy * big], [a[0] + dx * big, a[1] + dy * big], s);
          },
          arrow(a, b, s = {}) {
            const ax = sx(a[0]), ay = sy(a[1]), bx = sx(b[0]), by = sy(b[1]), len = Math.hypot(bx - ax, by - ay);
            if (len < 1) return;
            const ux = (bx - ax) / len, uy = (by - ay) / len, head = Math.min(s.head ?? 9, len * .5);
            out.push(`<line x1="${ax}" y1="${ay}" x2="${bx - ux * head * .6}" y2="${by - uy * head * .6}" ${stroke(s)}/>`);
            out.push(`<polygon points="${bx},${by} ${bx - ux * head - uy * head * .5},${by - uy * head + ux * head * .5} ${bx - ux * head + uy * head * .5},${by - uy * head - ux * head * .5}" fill="${color(s.color)}"${s.opacity != null ? ` fill-opacity="${s.opacity}"` : ''}/>`);
          },
          circle(c, r, s = {}) {   // r in the x axis's units
            const rx = Math.abs(sx(c[0] + r) - sx(c[0])), ry = Math.abs(sy(c[1] + r) - sy(c[1]));
            out.push(`<ellipse cx="${sx(c[0])}" cy="${sy(c[1])}" rx="${rx}" ry="${ry}" ${s.fill ? fill({color: s.fill, opacity: s.fillOpacity, stroke: s.color ?? s.fill}) : stroke(s)}/>`);
          },
          point(x, y, s = {}) {
            if (!Number.isFinite(x) || !Number.isFinite(y)) return;
            const r = s.r ?? 4.2, c = color(s.color || 'ink');
            out.push(s.hollow ? `<circle cx="${sx(x)}" cy="${sy(y)}" r="${r}" fill="${C.paper}" stroke="${c}" stroke-width="1.8"/>`
              : `<circle cx="${sx(x)}" cy="${sy(y)}" r="${r}" fill="${c}"${s.opacity != null ? ` fill-opacity="${s.opacity}"` : ''}/>`);
            if (s.label) label(x, y, s.label, {color: s.color, dx: s.labelDx ?? 12, dy: s.labelDy ?? -12, anchor: 'left'});
          },
          text(x, y, str, s = {}) { label(x, y, str, s); },
          field(f, s = {}) {
            const n = s.n ?? 17, m = Math.max(5, Math.round(n * (height - pad.t - pad.b) / (width - pad.l - pad.r)));
            const cell = Math.min((width - pad.l - pad.r) / n, (height - pad.t - pad.b) / m), len = cell * (s.scale ?? .7);
            const parts = [];
            for (let i = 0; i < n; i++) for (let j = 0; j < m; j++) {
              const x = x0 + (x1 - x0) * (i + .5) / n, y = y0 + (y1 - y0) * (j + .5) / m;
              let v; try { v = f(x, y); } catch (_) { continue; }
              if (!v || !Number.isFinite(v[0]) || !Number.isFinite(v[1])) continue;
              const px = v[0] / (x1 - x0) * (width - pad.l - pad.r), py = -v[1] / (y1 - y0) * (height - pad.t - pad.b), norm = Math.hypot(px, py);
              if (norm < 1e-12) continue;
              const ux = px / norm * len / 2, uy = py / norm * len / 2, cx = sx(x), cy = sy(y);
              parts.push(`M${(cx - ux).toFixed(1)},${(cy - uy).toFixed(1)}L${(cx + ux).toFixed(1)},${(cy + uy).toFixed(1)}`);
              if (s.arrows !== false) parts.push(`M${(cx + ux - ux * .45 - uy * .3).toFixed(1)},${(cy + uy - uy * .45 + ux * .3).toFixed(1)}L${(cx + ux).toFixed(1)},${(cy + uy).toFixed(1)}L${(cx + ux - ux * .45 + uy * .3).toFixed(1)},${(cy + uy - uy * .45 - ux * .3).toFixed(1)}`);
            }
            out.push(`<path d="${parts.join('')}" ${stroke({color: s.color || 'muted', width: s.width ?? 1.2, opacity: s.opacity ?? .7})}/>`);
          },
          contour(F, s = {}) {   // the curve F(x, y) = level, by marching squares
            const level = s.level ?? 0, n = s.n ?? 90, m = Math.round(n * (height - pad.t - pad.b) / (width - pad.l - pad.r));
            const val = [];
            for (let i = 0; i <= n; i++) { val.push([]); for (let j = 0; j <= m; j++) { let v; try { v = F(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * j / m) - level; } catch (_) { v = NaN; } val[i].push(v); } }
            const X = i => sx(x0 + (x1 - x0) * i / n), Y = j => sy(y0 + (y1 - y0) * j / m), d = [];
            for (let i = 0; i < n; i++) for (let j = 0; j < m; j++) {
              const a = val[i][j], b = val[i + 1][j], c = val[i + 1][j + 1], e = val[i][j + 1];
              if (![a, b, c, e].every(Number.isFinite)) continue;
              const cross = [];
              if ((a > 0) !== (b > 0)) cross.push([X(i + a / (a - b)), Y(j)]);
              if ((b > 0) !== (c > 0)) cross.push([X(i + 1), Y(j + b / (b - c))]);
              if ((c > 0) !== (e > 0)) cross.push([X(i + 1 - c / (c - e)), Y(j + 1)]);
              if ((e > 0) !== (a > 0)) cross.push([X(i), Y(j + 1 - e / (e - a))]);
              for (let k = 0; k + 1 < cross.length; k += 2) d.push(`M${cross[k][0].toFixed(1)},${cross[k][1].toFixed(1)}L${cross[k + 1][0].toFixed(1)},${cross[k + 1][1].toFixed(1)}`);
            }
            out.push(`<path d="${d.join('')}" ${stroke(s)}/>`);
          },
          handle(P, s = {}) {
            const x = P.x, y = P.y, i = handles.length;
            handles.push({P, s});
            const c = color(s.color || 'accent');
            grips.push(`<circle cx="${sx(x)}" cy="${sy(y)}" r="7" fill="${c}" stroke="${C.paper}" stroke-width="2.5"/>`,
                       `<circle class="kv-hit" data-h="${i}" cx="${sx(x)}" cy="${sy(y)}" r="18" fill="transparent"/>`);
            if (s.label) label(x, y, s.label, {color: s.color || 'accent', dx: 14, dy: -14, anchor: 'left'});
          },
        };
        draw && draw(p);
        out.push('</g>', ...grips);   // handles above the clip, so one at the edge can still be grabbed
        svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
        svg.setAttribute('height', height);
        svg.innerHTML = `<defs><clipPath id="${clipId}"><rect x="${pad.l}" y="${pad.t}" width="${width - pad.l - pad.r}" height="${height - pad.t - pad.b}"/></clipPath></defs>` +
          out.join('');
        el.classList.toggle('kv-drag', handles.length > 0);
        labels.innerHTML = lbl.map(l => {
          const tr = l.anchor === 'left' ? 'translate(0,-50%)' : l.anchor === 'right' ? 'translate(-100%,-50%)' : 'translate(-50%,-50%)';
          return `<div class="kv-lbl" style="left:${l.x}px;top:${l.y}px;transform:${tr};color:${color(l.color || 'ink')}${l.size ? `;font-size:${l.size}px` : ''}">${l.plain ? esc(l.text) : rich(l.text, tex).slice(3, -4)}</div>`;
        }).join('');
        keepInside(el, labels);
      }

      svg.addEventListener('pointerdown', e => {
        const hit = e.target.closest && e.target.closest('[data-h]');
        if (!hit) return;
        drag = handles[+hit.dataset.h];
        svg.setPointerCapture(e.pointerId); e.preventDefault();
      });
      svg.addEventListener('pointermove', e => {
        if (!drag || !frame) return;
        const r = svg.getBoundingClientRect(), k = frame.width / r.width;
        let x = frame.ix((e.clientX - r.left) * k), y = frame.iy((e.clientY - r.top) * k);
        x = Math.max(frame.x0, Math.min(frame.x1, x)); y = Math.max(frame.y0, Math.min(frame.y1, y));
        if (drag.s.constrain) { const v = drag.s.constrain(x, y); if (v && Number.isFinite(v[0]) && Number.isFinite(v[1])) [x, y] = v; else return; }
        drag.P.x = x; drag.P.y = y; drag.P.value = [x, y];
        changed();
      });
      const end = () => { drag = null; };
      svg.addEventListener('pointerup', end); svg.addEventListener('pointercancel', end);

      const item = {render, fail(e) { errorBox(el, e); }};
      views.push(item); live.push(item);
      try { render(); } catch (e) { item.fail(e); }
      return {element: el};
    };

    // ----- 3D -----
    K.space = (o, draw) => {
      const el = document.createElement('div');
      el.className = 'kv-view kv-turn';
      el.innerHTML = '<canvas></canvas>';
      const canvas = el.firstChild, labels = document.createElement('div');
      el.appendChild(labels);
      place(el, false); row = null;
      const ctx = canvas.getContext('2d');
      let yaw = o.yaw ?? -0.75, pitch = o.pitch ?? 0.45, turning = null;
      const [x0, x1] = o.x || [-2, 2], [y0, y1] = o.y || [-2, 2], [z0, z1] = o.z || [-2, 2], zs = o.zscale ?? .75;

      function render() {
        const width = Math.max(240, el.clientWidth || 600), height = o.height || Math.max(260, Math.min(460, width * .7));
        const dpr = window.devicePixelRatio || 1;
        canvas.width = width * dpr; canvas.height = height * dpr; canvas.style.height = height + 'px';
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, width, height);
        const cy = Math.cos(yaw), syw = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch), scale = Math.min(width, height) * .38;
        const norm = (x, y, z) => [2 * (x - x0) / (x1 - x0) - 1, 2 * (y - y0) / (y1 - y0) - 1, (2 * (z - z0) / (z1 - z0) - 1) * zs];
        const view = (x, y, z) => {
          const [X, Y, Z] = norm(x, y, z), a = X * cy - Y * syw, b = X * syw + Y * cy;
          const up = Z * cp + b * sp, depth = b * cp - Z * sp, f = 1 / (1 + depth * .12);
          return [width / 2 + a * scale * f, height / 2 + 12 - up * scale * f, depth];
        };
        const items = [], lbl = [];
        const inside = z => z >= z0 - (z1 - z0) * 1e-6 && z <= z1 + (z1 - z0) * 1e-6;
        const shade = (hex, k) => { const c = toRgb(color(hex)); return c.map(v => Math.round(v * k)); };
        const light = [-.4, .5, .77];
        const s = {
          surface(f, st = {}) {
            const [a0, a1] = st.x || [x0, x1], [b0, b1] = st.y || [y0, y1];
            s.patch((u, v) => { let z; try { z = f(u, v); } catch (_) { z = NaN; } return [u, v, z]; }, [a0, a1], [b0, b1], st);
          },
          patch(F, [u0, u1], [v0, v1], st = {}) {
            const n = st.n ?? 34, m = st.m ?? n, grid = [];
            for (let i = 0; i <= n; i++) { grid.push([]); for (let j = 0; j <= m; j++) grid[i].push(F(u0 + (u1 - u0) * i / n, v0 + (v1 - v0) * j / m)); }
            const base = color(st.color || 'blue');
            for (let i = 0; i < n; i++) for (let j = 0; j < m; j++) {
              const q = [grid[i][j], grid[i + 1][j], grid[i + 1][j + 1], grid[i][j + 1]];
              if (!q.every(p => p && p.every(Number.isFinite) && inside(p[2]) && p[0] >= x0 && p[0] <= x1 && p[1] >= y0 && p[1] <= y1)) continue;
              const w = q.map(p => norm(...p)), e1 = sub(w[2], w[0]), e2 = sub(w[3], w[1]), nrm = cross(e1, e2), len = Math.hypot(...nrm) || 1;
              const k = .55 + .45 * Math.abs((nrm[0] * light[0] + nrm[1] * light[1] + nrm[2] * light[2]) / len);
              const pr = q.map(p => view(...p));
              items.push({depth: pr.reduce((t, p) => t + p[2], 0) / 4, kind: 'quad', pts: pr, fill: shade(base, k), opacity: st.opacity ?? .92, mesh: st.mesh ?? true});
            }
          },
          curve(f, [t0, t1], st = {}) {
            const n = st.samples ?? 200; let prev = null;
            for (let i = 0; i <= n; i++) {
              const p = f(t0 + (t1 - t0) * i / n);
              const ok = p && p.every(Number.isFinite) && inside(p[2]);
              if (ok && prev) { const a = view(...prev), b = view(...p); items.push({depth: (a[2] + b[2]) / 2 - .01, kind: 'seg', a, b, color: color(st.color || 'accent'), width: st.width ?? 2.6, dash: st.dash}); }
              prev = ok ? p : null;
            }
          },
          segment(a, b, st = {}) { const A = view(...a), B = view(...b); items.push({depth: (A[2] + B[2]) / 2 - .01, kind: 'seg', a: A, b: B, color: color(st.color || 'ink'), width: st.width ?? 2, dash: st.dash}); },
          arrow(a, b, st = {}) { s.segment(a, b, st); const A = view(...a), B = view(...b); items.push({depth: B[2] - .02, kind: 'head', a: A, b: B, color: color(st.color || 'ink')}); },
          point(p, st = {}) { const P = view(...p); items.push({depth: P[2] - .05, kind: 'dot', p: P, color: color(st.color || 'ink'), r: st.r ?? 4.5}); if (st.label) lbl.push({x: P[0] + 10, y: P[1] - 10, text: st.label, color: st.color, anchor: 'left'}); },
          text(p, str, st = {}) { const P = view(...p); lbl.push({x: P[0] + (st.dx ?? 0), y: P[1] + (st.dy ?? 0), text: str, color: st.color, anchor: st.anchor}); },
        };
        // three axes through the origin (or the box's low corner when the origin is outside), named at their far ends
        if (o.axes ?? true) {
          const at = (lo, hi) => lo <= 0 && hi >= 0 ? 0 : lo, ox = at(x0, x1), oy = at(y0, y1), oz = at(z0, z1);
          for (const [a, b, name] of [[[x0, oy, oz], [x1, oy, oz], o.xlabel || 'x'], [[ox, y0, oz], [ox, y1, oz], o.ylabel || 'y'], [[ox, oy, z0], [ox, oy, z1], o.zlabel || 'z']]) {
            const A = view(...a), B = view(...b), l = Math.hypot(B[0] - A[0], B[1] - A[1]) || 1;
            items.push({depth: (A[2] + B[2]) / 2, kind: 'seg', a: A, b: B, color: C.axis, width: 1.2});
            items.push({depth: B[2] - .02, kind: 'head', a: A, b: B, color: C.axis});
            lbl.push({x: B[0] + (B[0] - A[0]) / l * 12, y: B[1] + (B[1] - A[1]) / l * 12, text: '$' + name + '$', color: 'muted'});
          }
          if (z0 < 0 && z1 > 0) {   // the plane z = 0, faintly
            const r = [[x0, y0, 0], [x1, y0, 0], [x1, y1, 0], [x0, y1, 0]].map(p => view(...p));
            items.push({depth: 8, kind: 'quad', pts: r, fill: toRgb(C.faint), opacity: .1, mesh: false, edge: C.grid});
          }
        }
        draw && draw(s);
        items.sort((a, b) => b.depth - a.depth);
        for (const it of items) {
          if (it.kind === 'quad') {
            ctx.beginPath(); it.pts.forEach(([x, y], i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)); ctx.closePath();
            ctx.fillStyle = `rgba(${it.fill.join(',')},${it.opacity})`; ctx.fill();
            if (it.mesh) { ctx.strokeStyle = theme === 'dark' ? 'rgba(0,0,0,.25)' : 'rgba(255,255,255,.35)'; ctx.lineWidth = .6; ctx.stroke(); }
            else if (it.edge) { ctx.strokeStyle = it.edge; ctx.lineWidth = 1; ctx.stroke(); }
          } else if (it.kind === 'seg') {
            ctx.beginPath(); ctx.moveTo(it.a[0], it.a[1]); ctx.lineTo(it.b[0], it.b[1]);
            ctx.strokeStyle = it.color; ctx.lineWidth = it.width; ctx.lineCap = 'round'; ctx.setLineDash(it.dash ? [6, 5] : []); ctx.stroke(); ctx.setLineDash([]);
          } else if (it.kind === 'head') {
            const dx = it.b[0] - it.a[0], dy = it.b[1] - it.a[1], l = Math.hypot(dx, dy) || 1, ux = dx / l, uy = dy / l, h = 10;
            ctx.beginPath(); ctx.moveTo(it.b[0], it.b[1]); ctx.lineTo(it.b[0] - ux * h - uy * h * .5, it.b[1] - uy * h + ux * h * .5);
            ctx.lineTo(it.b[0] - ux * h + uy * h * .5, it.b[1] - uy * h - ux * h * .5); ctx.closePath(); ctx.fillStyle = it.color; ctx.fill();
          } else if (it.kind === 'dot') {
            ctx.beginPath(); ctx.arc(it.p[0], it.p[1], it.r, 0, Math.PI * 2); ctx.fillStyle = it.color; ctx.fill();
            ctx.lineWidth = 2; ctx.strokeStyle = C.paper; ctx.stroke();
          }
        }
        labels.innerHTML = lbl.map(l => {
          const tr = l.anchor === 'left' ? 'translate(0,-50%)' : l.anchor === 'right' ? 'translate(-100%,-50%)' : 'translate(-50%,-50%)';
          return `<div class="kv-lbl" style="left:${l.x}px;top:${l.y}px;transform:${tr};color:${color(l.color || 'ink')}">${rich(l.text, tex).slice(3, -4)}</div>`;
        }).join('');
        keepInside(el, labels);
      }
      canvas.addEventListener('pointerdown', e => { turning = [e.clientX, e.clientY, yaw, pitch]; canvas.setPointerCapture(e.pointerId); });
      canvas.addEventListener('pointermove', e => {
        if (!turning) return;
        yaw = turning[2] - (e.clientX - turning[0]) * .01;
        if (e.pointerType !== 'touch') pitch = Math.max(-.2, Math.min(1.5, turning[3] + (e.clientY - turning[1]) * .01));
        changed();
      });
      const end = () => { turning = null; };
      canvas.addEventListener('pointerup', end); canvas.addEventListener('pointercancel', end);
      const item = {render, fail(e) { errorBox(el, e); }};
      views.push(item); live.push(item);
      try { render(); } catch (e) { item.fail(e); }
      return {element: el, turn(y, p) { yaw = y; if (p != null) pitch = p; changed(); }};
    };

    // ----- statements and how they follow from each other -----
    /* nodes: [{id, label, note}], edges: [{from, to, kind: 'implies' | 'not' | 'equiv', label, note}]. Nodes are laid
       out in rows by what implies what; a click on a node or an arrow shows its note (a proof idea, a counterexample). */
    K.graph = o => {
      const el = document.createElement('div');
      el.className = 'kv-view';
      el.innerHTML = '<svg xmlns="http://www.w3.org/2000/svg"></svg>';
      const svg = el.firstChild, layer = document.createElement('div'), detail = document.createElement('div');
      el.appendChild(layer);
      detail.className = 'kv-detail kv-note';
      place(el, false); root.appendChild(detail); row = null;
      const nodes = o.nodes.map(n => ({...n})), byId = new Map(nodes.map(n => [n.id, n])), edges = o.edges.filter(e => byId.has(e.from) && byId.has(e.to));
      let selected = null;
      // rows: the longest chain of implications above a statement
      const level = new Map(nodes.map(n => [n.id, n.row ?? 0]));
      if (!nodes.some(n => n.row != null)) for (let pass = 0; pass < nodes.length; pass++)
        for (const e of edges) if (e.kind !== 'not' && e.kind !== 'equiv') level.set(e.to, Math.max(level.get(e.to), level.get(e.from) + 1));
      const rows = [];
      for (const n of nodes) (rows[level.get(n.id)] ||= []).push(n);
      const hint = o.hint ?? '点一个方框或箭头，看它的说明。';
      const show = () => { detail.innerHTML = rich(selected ? (selected.note || selected.label || '') : hint, tex); };

      function render() {
        const width = Math.max(260, el.clientWidth || 600), rowGap = o.rowGap ?? 92;
        layer.innerHTML = '';
        for (const n of nodes) {
          const d = document.createElement('div');
          d.className = 'kv-node' + (selected === n ? ' on' : '');
          d.innerHTML = rich(n.label, tex).slice(3, -4);
          d.addEventListener('click', () => { selected = selected === n ? null : n; show(); changed(); });
          layer.appendChild(d); n.el = d;
        }
        const used = rows.filter(Boolean);
        used.forEach((list, r) => list.forEach((n, i) => {
          n.w = n.el.offsetWidth; n.h = n.el.offsetHeight;
          n.cx = width * (i + 1) / (list.length + 1); n.cy = 34 + r * rowGap;
          n.el.style.left = (n.cx - n.w / 2) + 'px'; n.el.style.top = (n.cy - n.h / 2) + 'px';
        }));
        const height = 34 + (used.length - 1) * rowGap + 34;
        const border = (n, tx, ty) => {   // where the line to (tx, ty) leaves n's box
          const dx = tx - n.cx, dy = ty - n.cy, sx = (n.w / 2 + 4) / Math.abs(dx || 1e-9), sy = (n.h / 2 + 4) / Math.abs(dy || 1e-9), k = Math.min(sx, sy);
          return [n.cx + dx * k, n.cy + dy * k];
        };
        const out = [];
        edges.forEach((e, idx) => {
          const a = byId.get(e.from), b = byId.get(e.to), twin = edges.some(f => f !== e && f.from === e.to && f.to === e.from);
          const mx = (a.cx + b.cx) / 2, my = (a.cy + b.cy) / 2, len = Math.hypot(b.cx - a.cx, b.cy - a.cy) || 1;
          const bend = twin ? 22 : 0, cx = mx - (b.cy - a.cy) / len * bend, cy = my + (b.cx - a.cx) / len * bend;
          const [sx, sy] = border(a, cx, cy), [ex, ey] = border(b, cx, cy);
          const not = e.kind === 'not', col = not ? C.red : selected === e ? C.accent : C.ink2;
          const tx = ex - cx, ty = ey - cy, tl = Math.hypot(tx, ty) || 1, ux = tx / tl, uy = ty / tl, h = 9;
          const head = (x, y, ux, uy) => `<polygon points="${x},${y} ${x - ux * h - uy * h * .5},${y - uy * h + ux * h * .5} ${x - ux * h + uy * h * .5},${y - uy * h - ux * h * .5}" fill="${col}"/>`;
          out.push(`<g class="kv-edge" data-e="${idx}"><path d="M${sx},${sy} Q${cx},${cy} ${ex},${ey}" stroke="transparent" stroke-width="16" fill="none"/>` +
            `<path d="M${sx},${sy} Q${cx},${cy} ${ex},${ey}" stroke="${col}" stroke-width="${selected === e ? 2.4 : 1.6}" fill="none"${not ? ' stroke-dasharray="5 4"' : ''}/>` +
            head(ex, ey, ux, uy) + (e.kind === 'equiv' ? head(sx, sy, (sx - cx) / (Math.hypot(sx - cx, sy - cy) || 1), (sy - cy) / (Math.hypot(sx - cx, sy - cy) || 1)) : ''));
          const qx = .25 * sx + .5 * cx + .25 * ex, qy = .25 * sy + .5 * cy + .25 * ey;
          if (not) out.push(`<g stroke="${C.red}" stroke-width="2.2"><line x1="${qx - 5}" y1="${qy - 5}" x2="${qx + 5}" y2="${qy + 5}"/><line x1="${qx - 5}" y1="${qy + 5}" x2="${qx + 5}" y2="${qy - 5}"/></g>`);
          if (e.label) out.push(`<text x="${qx + 9}" y="${qy - 6}" font-size="11" fill="${col}">${esc(e.label)}</text>`);
          out.push('</g>');
        });
        svg.setAttribute('viewBox', `0 0 ${width} ${height}`); svg.setAttribute('height', height);
        el.style.height = height + 'px';
        svg.innerHTML = out.join('');
        svg.querySelectorAll('[data-e]').forEach(g => g.addEventListener('click', () => { const e = edges[+g.dataset.e]; selected = selected === e ? null : e; show(); changed(); }));
      }
      show();
      const item = {render, fail(e) { errorBox(el, e); }};
      views.push(item); live.push(item);
      try { render(); } catch (e) { item.fail(e); }
      return {element: el, select(id) { selected = byId.get(id) || null; show(); changed(); }};
    };

    // redraw on resize; a program's own errors are the caller's to report
    if (window.ResizeObserver) { let w = root.clientWidth; new ResizeObserver(() => { if (root.clientWidth !== w) { w = root.clientWidth; changed(); } }).observe(root); }
    return K;
  }

  function toRgb(c) {
    if (c.startsWith('#')) { const h = c.length === 4 ? c.slice(1).split('').map(x => x + x).join('') : c.slice(1); return [0, 2, 4].map(i => parseInt(h.slice(i, i + 2), 16)); }
    const m = c.match(/[\d.]+/g); return m ? m.slice(0, 3).map(Number) : [128, 128, 128];
  }
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];

  /* Run a program — the body of a function of K — in root; errors go to onError and show where the picture would be. */
  function run(root, code, options = {}) {
    const K = create(root, options);
    try {
      (typeof code === 'function' ? code : new Function('K', '"use strict";\n' + code))(K);
    } catch (e) {
      const box = document.createElement('div'); box.className = 'kv-err';
      box.textContent = '这张图没能画出来：' + (e && e.message || e);
      root.appendChild(box);
      (options.onError || (() => {}))(String(e && e.message || e));
      throw e;
    }
    return K;
  }

  window.KnoteraKit = {create, run, fmt, version: 1};
})();
