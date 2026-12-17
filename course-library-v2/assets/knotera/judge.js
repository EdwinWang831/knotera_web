/* The judges' demo around the reader. classroom/demo.py serves knotera.html with this script first in <head>, so the
 * reader knows from its first line that it is the demo (window.KNOTERA_JUDGE) and in the iPad app's paper design
 * (assets/knotera/paper.css). Around it this adds what a judge needs and nothing else:
 *
 *   - 「林」 at the foot of the margin, where 「我」 is: 小林's panel, as the iPad app's 「我」 panel — what the AI is told
 *     about him with every question, his 疑问 still open and what he understood, the light (清晨 / 灯下 / 跟随系统),
 *     today's asks, and starting over;
 *   - a first card that says whose book this is and offers a walk-through: a few steps over the real reader, each
 *     lighting what to look at or press with the rest dimmed — 小林's doubt, 「还没懂」 and the answer that comes back
 *     with what of his record it was told, 「弄懂了」, what the AI now remembers — and 「?」 above 「林」 to walk it again;
 *   - a hint on the page with the step not yet done, for whoever looks round on their own;
 *   - questions suggested for each page (rendered by the reader above 「问这一页」), each with an answer prepared
 *     beforehand that stands in, said as such, when the model cannot answer now (today's asks used, a provider down).
 *
 * The reader tells this script what happens (knotera:judge events: ready, mark, ask, answer, solved, still) and offers
 * KNOTERA_JUDGE.api (render, theme, open, spread). Everything shown about 小林 comes from GET /api/demo/learner. */
(() => {
  const J = window.KNOTERA_JUDGE = {suggestions: [], prepared: null};
  const root = document.documentElement;
  root.classList.add('paper-book', 'judge');
  const store = {
    get: key => { try { return localStorage.getItem('knotera.judge.' + key); } catch { return null; } },
    set: (key, value) => { try { if (value == null) localStorage.removeItem('knotera.judge.' + key); else localStorage.setItem('knotera.judge.' + key, value); } catch {} },
  };
  // the light: what the home page passed on (?theme=), else what was chosen here before, else the system's
  const asked = new URLSearchParams(location.search).get('theme'), kept = store.get('theme');
  const light = ['light', 'dark'].includes(asked) ? asked : ['light', 'dark'].includes(kept) ? kept : null;
  if (light) root.dataset.theme = light;

  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  // text with $…$ formulas, as the reader writes them
  const tex = s => String(s ?? '').split(/(\$[^$]+\$)/).map(part => part.length > 2 && part.startsWith('$') && part.endsWith('$') && window.katex
    ? katex.renderToString(part.slice(1, -1), {throwOnError: false}) : esc(part)).join('');
  let learner = null, ready = false;

  // ---------- 小林, as the server keeps him for this visitor ----------
  async function load() {
    try {
      const r = await fetch('/api/demo/learner', {headers: {Accept: 'application/json'}});
      if (!r.ok) throw new Error(r.status);
      learner = await r.json();
    } catch { return; }
    J.suggestions = learner.suggestions || [];
    if (ready) J.api?.render();
    if (!$('judgePanel')?.hidden) paintPanel();
  }
  let again = 0;
  const reload = () => { clearTimeout(again); again = setTimeout(load, 350); };

  // An answer prepared beforehand, for a suggested question the model cannot answer now; never for a busy reader or
  // a question of the reader's own.
  J.prepared = (question, error) => {
    const ready = J.suggestions.find(s => s.question === question);
    if (!ready || error?.status === 409 || error?.status === 422 || error?.status === 404) return null;
    const why = error?.code === 'demo_limit' ? '今天的实时体验次数用完了' : '实时 AI 这会儿没有回应';
    return {answer: ready.answer, cites: ready.cites, note: why + '。下面是事先准备好的回答，不是刚才实时写的。'};
  };

  // ---------- the panel ----------
  const THEMES = [['light', '清晨'], ['dark', '灯下'], ['', '跟随系统']];
  function paintPanel() {
    const box = $('judgePanel'); if (!box || !learner) return;
    const L = learner, open = L.open || [], done = L.understood || [];
    const belief = b => `<li class="${b.held ? '' : 'gone'}"><b>${esc(b.label)}</b><span>${tex(b.text)}</span>${b.held ? '' : '<em>已经弄懂，不再告诉 AI</em>'}</li>`;
    const question = q => `<li><button type="button" data-jopen="${esc(q.id)}"><span>${tex(q.question || '（还没写下问题）')}</span><small>第 ${q.page} 页${q.still ? ` · 说过 ${q.still} 次还没懂` : ''}</small></button></li>`;
    const understood = q => `<li class="ok"><button type="button" data-jopen="${esc(q.id)}"><span>${tex(q.question || '')}</span>${q.conclusion ? `<small>结论：${tex(q.conclusion)}</small>` : ''}</button></li>`;
    const theme = root.dataset.theme || '';
    box.innerHTML = `<header><b>${esc(L.student)}</b><span>${esc(L.subject)} · ${esc(L.title)}</span></header>
      <p class="jsum">${tex(L.summary)}</p>
      <section><h3>AI 记得的小林<small>每次提问，这些和问题一起交给 AI</small></h3><ul class="jbeliefs">${L.beliefs.map(belief).join('')}</ul></section>
      <section><h3>${open.length ? `<span class="red">${open.length} 个疑问还没弄懂</span>` : '疑问都弄懂了'}${done.length ? `<small>${done.length} 个已弄懂</small>` : ''}</h3>
        <ul class="jqs">${open.map(question).join('')}${done.map(understood).join('')}</ul></section>
      <section><h3>外观</h3><div class="jseg" role="radiogroup" aria-label="外观">${THEMES.map(([v, label]) => `<button type="button" role="radio" aria-checked="${theme === v}" data-jtheme="${v}">${label}</button>`).join('')}</div></section>
      <section class="jfoot"><p>今天还能实时提问 <b>${L.left.asks}</b> 次${L.left.deep ? `，「深入分析」${L.left.deep} 次` : ''}。你的标记和提问只在这个浏览器里，${L.keep_days} 天没来会清除。</p>
        <div><button type="button" class="jbtn" data-jreset>重新开始</button><a class="jlink" href="https://knotera.cn/">回到 knotera.cn</a></div></section>`;
  }
  function openPanel(show = $('judgePanel').hidden) {
    const box = $('judgePanel'), me = $('judgeMe');
    box.hidden = !show; me.setAttribute('aria-expanded', String(show));
    if (!show) return;
    paintPanel(); load();
    const r = me.getBoundingClientRect(), narrow = innerWidth < 760;
    Object.assign(box.style, narrow ? {left: '12px', right: '12px', top: 'auto', bottom: '12px'}
      : {left: r.right + 12 + 'px', right: 'auto', top: 'auto', bottom: Math.max(12, innerHeight - r.bottom) + 'px'});
  }

  // ---------- the hint on the page, and the first card ----------
  const STEPS = [
    ['ask', '① 在左边原文上拖一个框，选「疑问」，写下问题后回车；或者点「问这一页」左边的「推荐」。'],
    ['answer', '② 回答写在右边：标着页码的原文引用点一下就跳过去；需要时 AI 会画一张能拖动的图。'],
    ['settle', '③ 懂了点「弄懂了」，没懂点「还没懂」：AI 会记住，下一次换个讲法。'],
  ];
  const done = new Set((store.get('steps') || '').split(',').filter(Boolean));
  function step(key) {
    if (done.has(key)) return;
    done.add(key); store.set('steps', [...done].join(','));
    paintHint(true);
  }
  function paintHint(changed = false) {
    const hint = $('judgeHint'); if (!hint) return;
    const next = STEPS.find(([key]) => !done.has(key));
    hint.classList.toggle('all', !next);
    hint.innerHTML = `<span class="jdots">${STEPS.map(([key]) => `<i class="${done.has(key) ? 'on' : ''}"></i>`).join('')}</span><span class="jtext">${next ? next[1]
      : '三步都试过了。左下角「林」里是 AI 现在记得的小林。'}</span><button type="button" class="jx" data-jhint aria-label="收起提示">${next ? '收起' : '好'}</button>`;
    hint.hidden = T.on || store.get('hint') === 'off' || (!next && !changed);
    if (!next && changed) setTimeout(() => { hint.hidden = true; }, 6000);
  }
  function welcome() {
    if (store.get('welcomed')) return paintHint();
    const card = document.createElement('div');
    card.id = 'judgeWelcome'; card.setAttribute('role', 'dialog'); card.setAttribute('aria-label', '体验说明');
    card.innerHTML = `<div class="jcard"><h2>这是小林的书</h2>
      <p>knotera 真实的阅读器，接的是真实的 AI。<b>小林</b>大一，读到数学分析下册第一章，卡在用 ε 刻画上极限。你来替他读、替他问。</p>
      <p class="jlead">先跟着走一遍：AI 怎么记住他卡在哪，怎么换个讲法帮他弄懂。两分钟左右。</p>
      <div class="jacts"><button type="button" class="jbtn" data-jtour>带我走一遍</button><button type="button" class="jlink" data-jstart="">自己看看</button></div></div>`;
    document.body.append(card);
    card.querySelector('[data-jtour]').focus();
  }

  // ---------- the walk-through ----------
  // A few steps over the real reader with the rest of the page dimmed. A step that shows something goes on with
  // 「下一步」; one that asks for a press lights just that and goes on when the reader says it happened (the
  // knotera:judge events), so what answers is the real AI. While it runs, the page takes no other clicks or keys.
  const narrow = () => innerWidth <= 760;
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const shown = el => { if (!el?.isConnected) return false; const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden'; };
  // the part of it that can be seen: cut by every box round it that clips (an answer scrolled inside its card, the page)
  function seen(el) {
    const r = el.getBoundingClientRect(); let l = r.left, t = r.top, rt = r.right, b = r.bottom;
    for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) {
      if (getComputedStyle(a).overflow === 'visible') continue;
      const q = a.getBoundingClientRect();
      l = Math.max(l, q.left); t = Math.max(t, q.top); rt = Math.min(rt, q.right); b = Math.min(b, q.bottom);
    }
    return rt - l > 2 && b - t > 2 ? {x: l - 6, y: t - 6, w: rt - l + 12, h: b - t + 12} : null;
  }
  const T = {on: false, i: 0, list: [], rects: [], raf: 0, missing: 0, stuck: false, failed: '', drawn: ''};
  const doubt = () => document.querySelector('.yn.open[data-id="k2"]');
  function walk() {
    const stuck = learner?.open?.find(q => q.id === 'k2');
    return [
      {text: narrow() ? '这是书。右上角的按钮把它翻到另一面：「你的第 1 页」，小林在这一页留下的批注和问答。'
        : '左边是书，右边是「你的第 1 页」：小林在这一页留下的批注和问答，跟着书一起翻。',
        at: () => [narrow() ? $('foldBtn') : $('flatF')?.querySelector('.fbox')]},
      ...(!stuck ? [] : [
        {text: `红色是「疑问」。小林卡在定理 1 这一句，问过 AI，说过 ${stuck.still || 1} 次还没懂。`, enter: () => J.api?.open('k2'),
          at: () => [...document.querySelectorAll('.hl[data-mark="k2"]'), doubt()]},
        {text: '替他点「还没懂」。AI 会知道他又一次没懂，换一种讲法。', press: 'still', bring: true, at: () => [doubt()?.querySelector('[data-still]')]},
        {text: 'AI 正在写：真实的模型，一般要 10 到 30 秒。', wait: 'answer', at: () => [doubt()]},
        {text: '回答下面这一行，是 AI 这次参考的小林的记录：他卡在哪、说过几次没懂、什么讲法对他管用。它照着这些换了讲法。',
          optional: true, bring: true, at: () => [[...doubt()?.querySelectorAll('.learnt') || []].at(-1)]},
        {text: '读懂了，就替他点「弄懂了」，写一句他的话（也可以不写），回车。', press: 'solved', bring: true,
          at: () => [doubt()?.querySelector('form.solve') || doubt()?.querySelector('[data-solving]')]},
      ]),
      {text: stuck ? '这是 AI 记得的小林。「卡在 ε 刻画」那一条划掉了：以后的回答不会再当他还卡在这里。'
        : '这是 AI 记得的小林，每次提问都和问题一起交给 AI。他卡住的地方已经弄懂了；想从头再看，点下面的「重新开始」。',
        enter: () => openPanel(true), leave: () => openPanel(false), at: () => [$('judgePanel')]},
      {text: '轮到你了：在原文上拖一个框问一句，或者点「推荐」挑一个，比如让 AI 画一张图。想再走一遍，点「林」旁边的「?」。',
        at: () => [document.querySelector('.dock [data-jsuggest]')]},
    ];
  }
  async function tour(keys = false) {
    if (T.on || T.starting) return;
    T.starting = true;
    $('judgeWelcome')?.remove(); store.set('welcomed', '1');
    openPanel(false); if ($('judgeHint')) $('judgeHint').hidden = true;
    try { if (!learner) await load(); await J.api?.spread?.(); } finally { T.starting = false; }
    const box = document.createElement('div');
    box.id = 'jtour'; box.className = 'jtour';
    box.innerHTML = `<svg aria-hidden="true"><defs><mask id="jtourHoles"><rect width="100%" height="100%" fill="#fff"/><g></g></mask></defs>`
      + `<rect class="jtour-shade" width="100%" height="100%" mask="url(#jtourHoles)"/><g class="jtour-rings"></g></svg><div class="jtour-card" role="dialog" aria-label="引导" aria-live="polite"></div>`;
    document.body.append(box);
    Object.assign(T, {on: true, keys, list: walk(), i: -1, drawn: ''});
    go(0);
    T.raf = requestAnimationFrame(follow);
  }
  function go(i) {
    T.list[T.i]?.leave?.();
    Object.assign(T, {i, missing: 0, stuck: false, failed: ''});
    const s = T.list[i];
    if (!s) return untour();
    s.enter?.();
    paintCard();
  }
  function untour() {
    T.list[T.i]?.leave?.();
    T.on = false; cancelAnimationFrame(T.raf); $('jtour')?.remove();
    paintHint();
  }
  function paintCard() {
    const s = T.list[T.i], card = $('jtour')?.querySelector('.jtour-card'); if (!s || !card) return;
    const last = T.i === T.list.length - 1, held = (s.press || s.wait) && !T.stuck && !T.failed;
    card.innerHTML = `<div class="jtour-n">${T.i + 1} / ${T.list.length}</div><p>${s.text}</p>${T.failed ? `<p class="jtour-why">${T.failed}</p>` : ''}
      <div class="jtour-acts">${last ? '<span></span>' : '<button type="button" class="jlink" data-tour="skip">跳过引导</button>'}${!held
        ? `<button type="button" class="jbtn" data-tour="next">${last ? '开始' : '下一步'}</button>`
        : s.wait ? '<span class="jtour-wait"><i></i>正在写</span>' : '<span class="jtour-wait">点亮着的按钮</span>'}</div>`;
    if (T.keys) card.querySelector('[data-tour="next"]')?.focus({preventScroll: true});   // started from the keyboard
  }
  // every frame: light what the step is about wherever it is now (pages scroll, cards open, the book folds)
  function follow() {
    if (!T.on) return;
    const s = T.list[T.i], els = (s.at?.() || []).filter(shown);
    if (s.bring && els.length && T.brought !== els.at(-1)) bring(T.brought = els.at(-1));
    T.rects = els.map(seen).filter(Boolean);
    if (T.rects.length) T.missing = 0;
    else if (!T.missing) T.missing = performance.now();
    else if (performance.now() - T.missing > 1200) {
      // what the step is about is not there (an answer without the line about 小林, a press that cannot be made now):
      // an optional step is left out, any other can be passed
      if (s.optional) go(T.i + 1);
      else if (!T.stuck) { T.stuck = true; paintCard(); }
    }
    if (!T.on) return;
    const box = $('jtour'), holes = T.rects.map(r => `<rect x="${r.x.toFixed(1)}" y="${r.y.toFixed(1)}" width="${r.w.toFixed(1)}" height="${r.h.toFixed(1)}" rx="10"/>`).join('');
    if (holes !== T.drawn) { box.querySelector('mask g').innerHTML = holes; box.querySelector('.jtour-rings').innerHTML = holes; T.drawn = holes; }
    place(box.querySelector('.jtour-card'));
    T.raf = requestAnimationFrame(follow);
  }
  // what is to be pressed or read, brought into view: on a wide window the answer scrolls inside its card (the notes
  // only move with the book), on a phone the notes scroll
  function bring(el) {
    const r = el.getBoundingClientRect(), smooth = matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth';
    if (narrow()) { if (r.top < 60 || r.bottom > innerHeight - 140) el.scrollIntoView({block: 'center', behavior: smooth}); return; }
    const box = el.closest('.ans'); if (!box) return;
    const b = box.getBoundingClientRect();
    if (r.bottom > b.bottom - 8) box.scrollBy({top: r.bottom - b.bottom + 16, behavior: smooth});
    else if (r.top < b.top + 8) box.scrollBy({top: r.top - b.top - 16, behavior: smooth});
  }
  // the card goes beside what is lit (right, left, under, over); on a phone along the foot, or the top when that is lit
  function place(card) {
    const W = innerWidth, H = innerHeight, m = 12, g = 14, rs = T.rects;
    if (narrow()) {
      const low = rs.length && rs.every(r => r.y + r.h / 2 > H * 0.55);
      card.style.cssText = `left:${m}px;right:${m}px;` + (low ? `top:${m}px` : `bottom:${m}px`);
      return;
    }
    const c = card.getBoundingClientRect();
    let x = (W - c.width) / 2, y = (H - c.height) / 2;
    if (rs.length) {
      const u = rs.reduce((a, r) => ({l: Math.min(a.l, r.x), t: Math.min(a.t, r.y), r: Math.max(a.r, r.x + r.w), b: Math.max(a.b, r.y + r.h)}), {l: Infinity, t: Infinity, r: -Infinity, b: -Infinity});
      const cy = clamp((u.t + u.b - c.height) / 2, m, H - c.height - m), cx = clamp((u.l + u.r - c.width) / 2, m, W - c.width - m);
      const right = [u.r + g, cy], left = [u.l - g - c.width, cy], under = [cx, u.b + g], over = [cx, u.t - g - c.height];
      const fits = ([px, py]) => px >= m && px + c.width <= W - m && py >= m && py + c.height <= H - m;
      // a small thing low down (「推荐」 in the bar at the foot) has the card over it rather than across the bar
      const low = u.r - u.l < c.width && (u.t + u.b) / 2 > H * 0.7;
      [x, y] = (low ? [over, right, left, under] : [right, left, under, over]).find(fits) || [cx, H - c.height - m];
    }
    card.style.cssText = `left:${x.toFixed(1)}px;top:${y.toFixed(1)}px`;
  }
  // the press a step asked for (or one further on, made early) moves it on; an answer that did not come says so
  function heard(type, detail) {
    const at = T.list.findIndex((s, i) => i >= T.i && (s.press === type || s.wait === type));
    if (at < 0) return;
    if (type === 'answer' && !detail.ok && !detail.prepared) {
      if (at !== T.i) go(at);
      T.failed = 'AI 这次没有答出来（今天的次数用完了，或者服务商出了错），可以先往下看。'; paintCard(); return;
    }
    go(at + 1);
  }
  const lit = (e, p) => e.target.closest?.('.jtour-card')
    || (T.list[T.i]?.press && !T.stuck && T.rects.some(r => p.clientX >= r.x && p.clientX <= r.x + r.w && p.clientY >= r.y && p.clientY <= r.y + r.h));
  for (const type of ['pointerdown', 'mousedown', 'click', 'dblclick', 'touchstart']) addEventListener(type, e => {
    if (!T.on || lit(e, e.touches?.[0] || e)) return;
    e.preventDefault(); e.stopPropagation();
    const card = type === 'pointerdown' && $('jtour')?.querySelector('.jtour-card');
    if (card) { card.classList.remove('nudge'); void card.offsetWidth; card.classList.add('nudge'); }
  }, {capture: true, passive: false});
  addEventListener('keydown', e => {
    if (!T.on) return;
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); untour(); return; }
    // keys stay with the card, and with what is lit for typing (the line written for 弄懂了)
    if (e.key !== 'Tab' && !e.target.closest?.('.jtour-card, textarea, input')) { e.preventDefault(); e.stopPropagation(); }
  }, true);

  // ---------- wiring ----------
  document.addEventListener('knotera:judge', e => {
    const {type, ok, prepared} = e.detail || {};
    if (type === 'ready') {
      ready = true;
      if (J.suggestions.length) J.api?.render();
      welcome();
    }
    if (type === 'ask') step('ask');
    if (type === 'answer' && (ok || prepared)) step('answer');
    if (type === 'solved' || type === 'still') step('settle');
    if (['mark', 'answer', 'solved', 'still'].includes(type)) reload();
    if (T.on) heard(type, e.detail || {});
  });
  document.addEventListener('click', async e => {
    const t = e.target.closest('[data-tour], [data-jtour], [data-jopen], [data-jtheme], [data-jreset], [data-jhint], [data-jstart], #judgeMe, #judgeHelp');
    if (!t) { if (!e.target.closest('#judgePanel') && $('judgePanel') && !$('judgePanel').hidden) openPanel(false); return; }
    if (t.dataset.tour) { if (t.dataset.tour === 'skip') untour(); else go(T.i + 1); return; }
    if (t.id === 'judgeHelp' || t.dataset.jtour !== undefined) return tour(e.detail === 0);
    if (t.id === 'judgeMe') return openPanel();
    if (t.dataset.jopen !== undefined) { openPanel(false); J.api?.open(t.dataset.jopen); return; }
    if (t.dataset.jtheme !== undefined) {
      const value = t.dataset.jtheme || null;
      J.api?.theme(value); store.set('theme', value); paintPanel(); return;
    }
    if (t.dataset.jhint !== undefined) { $('judgeHint').hidden = true; store.set('hint', 'off'); return; }
    if (t.dataset.jstart !== undefined) {
      document.getElementById('judgeWelcome')?.remove(); store.set('welcomed', '1'); paintHint();
      if (t.dataset.jstart) J.api?.open(t.dataset.jstart);
      return;
    }
    if (t.dataset.jreset !== undefined) {
      if (!confirm('回到小林最初的样子？你在这里做的标记和提问会清掉。')) return;
      const r = await fetch('/api/demo/reset', {method: 'POST'}).catch(() => null);
      if (!r?.ok) { alert((await r?.json().catch(() => null))?.detail || '没有重新开始，请稍后再试。'); return; }
      store.set('steps', null); store.set('hint', null);
      location.reload();
    }
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') { if ($('judgePanel') && !$('judgePanel').hidden) openPanel(false); }
  });
  document.addEventListener('DOMContentLoaded', () => {
    const me = document.createElement('button');
    me.type = 'button'; me.id = 'judgeMe'; me.className = 'me judge-me'; me.textContent = '林';
    me.title = '小林：AI 记得的他'; me.setAttribute('aria-haspopup', 'dialog'); me.setAttribute('aria-expanded', 'false');
    $('meBtn')?.before(me);
    const help = document.createElement('button');
    help.type = 'button'; help.id = 'judgeHelp'; help.className = 'me judge-me judge-help'; help.textContent = '?';
    help.title = '带我走一遍'; help.setAttribute('aria-label', '引导：带我走一遍');
    me.before(help);
    const panel = document.createElement('div');
    panel.id = 'judgePanel'; panel.className = 'jpanel'; panel.hidden = true; panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-label', '小林');
    document.body.append(panel);
    const hint = document.createElement('div');
    hint.id = 'judgeHint'; hint.className = 'jhint'; hint.hidden = true; hint.setAttribute('role', 'status');
    $('leafL')?.append(hint);
    load();
  });
})();
