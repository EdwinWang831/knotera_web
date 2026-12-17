/* knotera on the real library: reads subjects, materials, reading state and asks from the server, and writes back.
 * The app is served under /course-library-v2/. Anywhere else (the regression checks, the single-file build, a file://
 * page) or with ?demo, load() resolves to null without asking a server, and the page keeps its demo materials. */
window.KnoteraLive = (() => {
  // The judges' demo (classroom/demo.py) is the real library of one sample, served at its own host's root.
  const demo = !window.KNOTERA_JUDGE && (location.protocol === 'file:' || !location.pathname.includes('/course-library-v2/') || new URLSearchParams(location.search).has('demo'));
  const COLORS = ['yellow', 'pink', 'green', 'blue'];
  const CATEGORY = {textbook: '教材', board: '板书', slides: '课件', handout: '讲义', exercise: '习题与试卷', notes: '笔记', article: '论文与文章', other: '其他'};
  const PAGE_W = 1000;
  const json = {'Content-Type': 'application/json'};
  const range = n => Array.from({length: n}, (_, i) => i + 1);
  const stamp = v => !v ? 0 : typeof v === 'string' ? Date.parse(v) : v > 1e12 ? v : v * 1000;
  const uid = p => p + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);

  // Retypeset pages map to source pages through anchor pairs [retypeset page, source page].
  function translate(page, anchors, inverse = false) {
    if (!anchors?.length) return page;
    const pairs = anchors.map(([r, o]) => inverse ? [o, r] : [r, o]);
    const exact = pairs.find(([x]) => x === page);
    if (exact) return exact[1];
    if (page < pairs[0][0]) return pairs[0][1];
    for (let i = 0; i < pairs.length - 1; i++) {
      const [x0, y0] = pairs[i], [x1, y1] = pairs[i + 1];
      if (x0 <= page && page < x1) return Math.max(1, Math.round(y0 + (page - x0) * (y1 - y0) / (x1 - x0)));
    }
    return pairs.at(-1)[1];
  }

  /** What can change on the server while the pages stay the same: name, category, subject, processing. */
  function describe(M, m, sub) {
    const variant = M.live.variant;
    Object.assign(M, {label: m.title, title: m.title, short: m.title.slice(0, 12), subject: `${sub.name} · ${m.title}`,
      note: (CATEGORY[m.category] || '资料') + (m.source?.site ? ' · ' + m.source.site : '') + (variant ? ' · 清晰版' : '')});
    Object.assign(M.live, {subject: sub, category: m.category, processing: m.processing || null, source: m.source || null,
      organized: !!(m.retypeset || m.organization?.coverage)});
    return M;
  }
  /** One reading edition of a library material, in the shape the reader draws. */
  function material(m, sub, variant, boot) {
    const layout = (variant ? m.retypeset : m.original) || {};
    const total = Math.max(1, layout.page_count || m.page_count || 1), pages = range(total);
    const clamp = n => Math.max(1, Math.min(total, Math.round(n) || 1));
    const aspects = layout.page_aspects || [], ar = n => aspects[n - 1] || aspects[0] || 0.7071;
    const dims = Object.fromEntries(pages.map(n => [n, [PAGE_W, Math.round(PAGE_W / ar(n))]]));
    const toc = (layout.toc || []).filter(t => t[0] === 1 && t[2] >= 1 && t[2] <= total);
    const sections = toc.map((t, i) => ({title: t[1], from: t[2], to: (toc[i + 1]?.[2] || total + 1) - 1}));
    if (sections.length && sections[0].from > 1) sections.unshift({title: '封面与目录', from: 1, to: sections[0].from - 1});
    const sectionAt = n => sections.find(s => n >= s.from && n <= s.to)?.title || '';
    const pagemap = variant ? layout.pagemap || [] : null;
    const shown = page => clamp(variant ? translate(page, pagemap, true) : page);   // a source page in this edition
    const kps = m.organization?.result?.knowledge_points || [];
    const points = (kps.length ? kps.map(k => ({page: shown(k.page || 1), text: k.text || ''}))
      : sections.map(s => ({page: s.from, text: s.title}))).sort((a, b) => a.page - b.page);
    const key = m.document_id + (variant ? ':retypeset' : ''), state = boot.states?.[key] || {};
    const marks = (state.annotations || []).filter(a => a?.id && Number.isInteger(a.page)).map(a => ({
      id: a.id, page: clamp(a.page), color: COLORS.includes(a.color) ? a.color : 'yellow', kind: 'rem', comment: a.comment || '',
      rects: (a.rects?.length ? a.rects : [{x: a.x || 0, y: a.y || 0, w: a.w || .5, h: a.h || .1}]).map(r => ({x: +r.x, y: +r.y, w: +r.w, h: +r.h})),
      raw: a}));
    // Conversations: a root ask and its follow-ups. A thread asked from a question mark stays with that mark.
    const edition = variant ? 'retypeset' : 'original';
    const asks = (boot.asks || []).filter(a => a.doc_id === m.document_id && (a.reader_context?.variant || '') === variant && !a.trashed_at)
      .sort((a, b) => a.ts - b.ts || a.id - b.id);
    const byId = new Map(asks.map(a => [a.id, a]));
    const rootOf = a => { const seen = new Set(); while (a.reader_context?.parent_ask_id && byId.has(a.reader_context.parent_ask_id) && !seen.has(a.id)) { seen.add(a.id); a = byId.get(a.reader_context.parent_ask_id); } return a; };
    const turn = a => ({q: a.question || '', a: a.answer || '', logId: a.id, questionId: a.question_id, verification: a.reader_context?.grounding?.verification, routing: a.reader_context?.routing, visual: a.visual || null, learner: a.reader_context?.grounding?.learner || null,
      cites: [...new Set((a.cites || []).filter(c => (c.variant || 'original') === edition && c.page).map(c => clamp(c.page)))],
      quotes: (a.cites || []).map(c => (c.variant || 'original') === edition && c.page ? {...c, page: clamp(c.page)} : {n: []}), choices: {...(a.choices || {})}});
    const threads = new Map();
    for (const a of asks) { const r = rootOf(a); if (!threads.has(r.id)) threads.set(r.id, {root: r, turns: []}); threads.get(r.id).turns.push(turn(a)); }
    const qa = {}, pageQ = {}, taken = new Set();
    for (const mk of marks) {
      const ids = new Set(mk.raw.asks || []), mine = [...threads.values()].filter(t => ids.has(t.root.id));
      if (mine.length) { qa[mk.id] = mine.flatMap(t => t.turns); mine.forEach(t => taken.add(t.root.id)); }
    }
    for (const [id, t] of threads) {
      if (taken.has(id)) continue;
      const n = clamp(t.root.reader_context?.page || t.root.page || 1);
      (pageQ[n] ||= []).push({id: 'pq' + id, turns: t.turns, rect:t.root.reader_context?.rect, translation_ref:t.root.reader_context?.translation_ref});
    }
    const page = clamp(state.page || 1);
    const id = 'm' + m.material_id.slice(0, 10) + (variant ? 'rt' : '');
    return describe({
      id, kind: 'book', live: {materialId: m.material_id, docId: m.document_id, variant, resetAt: boot.annotation_reset_at || 0, fromSource: shown},
      edition: variant ? 'LaTeX 清晰版' : '原版',
      total, pages, PW: PAGE_W, PH: dims[1][1], dims, crop: {odd: [0, 0, 1, 1], even: [0, 0, 1, 1]},
      folio: Object.fromEntries(pages.map(n => [n, String(n)])), running: Object.fromEntries(pages.map(n => [n, sectionAt(n)])),
      sections, points, marks, asks: [], replies: [],
      src: n => `/api/documents/${encodeURIComponent(m.document_id)}/page/${n}.png${variant ? '?variant=retypeset' : ''}`,
      st: {page, qa, pageQ, open: null, last: stamp(state.updated), seen: new Set([page, ...marks.map(x => x.page)])},
    }, m, sub);
  }

  async function fetchLibrary() {
    const r = await fetch('/api/studia/bootstrap');
    if (!r.ok || !(r.headers.get('content-type') || '').includes('json')) return null;
    const boot = await r.json();
    let inbox = {items: [], mathpix_available: false};
    try { inbox = await (await fetch('/api/library/inbox')).json(); } catch {}
    return {boot, inbox};
  }
  /** Subjects and their materials from a bootstrap; materials already known keep their object (and reading state). */
  function build(boot, known = {}, subjects = []) {
    for (const s of boot.subjects || []) {
      let sub = subjects.find(x => x.serverId === s.id);
      if (!sub) { sub = {id: 's' + s.id.slice(0, 8), serverId: s.id, name: s.name, list: []}; subjects.push(sub); }
      sub.name = s.name; sub.list.length = 0;
    }
    const mats = {}, trash = [];
    for (const m of boot.materials || []) {
      const sub = subjects.find(s => s.serverId === m.subject_id);
      if (!sub) continue;
      if (m.trashed_at) { trash.push({materialId: m.material_id, title: m.title, subject: sub, category: m.category, pages: m.page_count, at: stamp(m.trashed_at)}); continue; }
      // The clear LaTeX edition is the one read when it exists.
      const variant = m.retypeset ? 'retypeset' : '', id = 'm' + m.material_id.slice(0, 10) + (variant ? 'rt' : '');
      const M = known[id] ? describe(known[id], m, sub) : material(m, sub, variant, boot);
      mats[M.id] = M; sub.list.push(M);
    }
    for (const q of boot.question_records || []) if (q.trashed_at) {
      const m = (boot.materials || []).find(m => m.document_id === q.document_id);
      trash.push({questionId:q.id, title:q.question?.text || '问答', subject:{name:m?.title || '资料'}, category:'question', at:stamp(q.trashed_at)});
    }
    trash.sort((a, b) => b.at - a.at);
    return {mats, subjects, trash};
  }
  async function load() {
    if (demo) return null;
    let got; try { got = await fetchLibrary(); } catch { return null; }
    if (!got) return null;
    const {mats, subjects, trash} = build(got.boot);
    const wanted = location.hash.slice(1), all = Object.values(mats);
    const initial = mats[wanted] || all.slice().sort((a, b) => b.st.last - a.st.last)[0] || null;
    return {mats, subjects, trash, inbox: got.inbox.items || [], mathpix: !!got.inbox.mathpix_available, initial};
  }
  /** Bring `lib` up to date with the server after an upload or a filing; returns the materials that are new. */
  async function refresh(lib, into) {
    const got = await fetchLibrary(); if (!got) return [];
    const {mats, trash} = build(got.boot, {...lib.mats, ...into}, lib.subjects);
    const added = Object.values(mats).filter(M => !lib.mats[M.id] && !into[M.id]);
    Object.assign(into, mats); Object.assign(lib.mats, mats); lib.trash = trash;
    lib.inbox.splice(0, lib.inbox.length, ...(got.inbox.items || [])); lib.mathpix = !!got.inbox.mathpix_available;
    return added;
  }

  // ---------- writing back: one queue per edition, so changes reach the server in order ----------
  const queues = new Map();
  function stateUrl(M) { return `/api/documents/${encodeURIComponent(M.live.docId)}/reader-state${M.live.variant ? '?variant=retypeset' : ''}`; }
  async function send(M, ops) {
    const body = {ops, ...(M.live.resetAt ? {annotation_reset_at: M.live.resetAt} : {})};
    const r = await fetch(stateUrl(M), {method: 'PATCH', headers: json, body: JSON.stringify(body)});
    if (r.status !== 405) { if (!r.ok) throw new Error('保存失败：' + r.status); return; }
    // Servers without PATCH: read, apply, write the whole state.
    const cur = await fetch(stateUrl(M)).then(x => x.ok ? x.json() : null).catch(() => null) || {page: 1, annotations: [], bookmarks: []};
    for (const op of ops) {
      if (op.op === 'page') cur.page = op.page;
      else if (op.op === 'delete') cur.annotations = cur.annotations.filter(a => a.id !== op.id);
      else if (op.op === 'put') { const i = cur.annotations.findIndex(a => a.id === op.annotation.id); if (i < 0) cur.annotations.push(op.annotation); else cur.annotations[i] = op.annotation; }
    }
    const put = await fetch(stateUrl(M), {method: 'PUT', headers: json, body: JSON.stringify({...cur, ...(M.live.resetAt ? {annotation_reset_at: M.live.resetAt} : {}), updated: Date.now()})});
    if (!put.ok) throw new Error('保存失败：' + put.status);
  }
  function save(M, ops, onError = e => console.warn(e)) {
    const next = (queues.get(M.id) || Promise.resolve()).catch(() => {}).then(() => send(M, ops));
    queues.set(M.id, next); next.catch(onError);
    return next;
  }
  const pageTimers = new Map();
  /** The reading place, saved once the reader settles on a page. */
  function savePage(M, page) {
    clearTimeout(pageTimers.get(M.id));
    pageTimers.set(M.id, setTimeout(() => save(M, [{op: 'page', page}]), 1500));
  }
  const annotation = mk => ({...(mk.raw || {}), id: mk.id, page: mk.page, type: mk.raw?.type || 'area', color: mk.color,
    rects: mk.rects, quote: mk.raw?.quote || '', comment: mk.comment || '', created: mk.raw?.created || Date.now()});
  function saveMark(M, mk, onError) { mk.raw = annotation(mk); return save(M, [{op: 'put', annotation: mk.raw}], onError); }
  function deleteMark(M, mk, onError) { return save(M, [{op: 'delete', id: mk.id}], onError); }
  async function trashQuestion(M, turns, mk, page) {
    await (queues.get(M.id) || Promise.resolve()).catch(() => {});
    const ids = turns.map(t => t.logId).filter(Number.isInteger);
    const id = turns.find(t => t.questionId)?.questionId || (ids.length ? 'knotera-ask-' + ids[0] : 'knotera-mark-' + mk.id);
    return post('/studia/questions/' + encodeURIComponent(id) + '/trash', {document_id:M.live.docId,
      question:{id,doc:M.id,page,text:turns[0]?.q || mk?.comment || '疑问'}, ask_ids:ids,
      annotation_id:mk?.id || null, variant:M.live.variant});
  }
  const restoreQuestion = id => post('/studia/questions/' + encodeURIComponent(id) + '/restore');

  // ---------- 问书 ----------
  // Hold back a formula until its closing $ or $$ arrives, so half-written LaTeX never flashes.
  function settled(text) {
    let open = -1, kind = '';
    for (let i = 0; i < text.length; i++) {
      if (text[i] !== '$' || text[i - 1] === '\\') continue;
      const token = text[i + 1] === '$' ? '$$' : '$';
      if (open < 0) { open = i; kind = token; } else if (token === kind) open = -1;
      i += token.length - 1;
    }
    return open < 0 ? text : text.slice(0, open);
  }
  /** Ask about a page or a region; `on.stage/delta/reset` follow the answer as it is written. Resolves with the
   *  recorded answer: {id, answer, cites}. Servers without the stream answer in one piece. */
  let pageActive = true;
  let pageRequests = new AbortController();
  const leaving = () => { pageActive = false; pageRequests.abort(); };
  addEventListener('beforeunload', leaving);
  addEventListener('pagehide', leaving);
  addEventListener('pageshow', () => { pageActive = true; if (pageRequests.signal.aborted) pageRequests = new AbortController(); });
  const pendingKey = M => 'knotera.ask.pending.' + M.live.docId + '.' + M.live.variant;
  function pendingAsk(M) { try { return JSON.parse(localStorage.getItem(pendingKey(M)) || 'null'); } catch { return null; } }
  function forgetAsk(M) { try { localStorage.removeItem(pendingKey(M)); } catch {} }
  function rememberAsk(M, value) { try { localStorage.setItem(pendingKey(M), JSON.stringify(value)); } catch {} }
  async function waitAsk(M, item, on = {}) {
    on.task?.(item.id);
    for (let i = 0; i < 600; i++) {
      if (!pageActive) { await new Promise(resolve => setTimeout(resolve, 1500)); continue; }
      let task;
      try { task = await api('/memory/ask/tasks/' + encodeURIComponent(item.id), {signal: pageRequests.signal}); }
      catch (e) { if (e.status === 404) { forgetAsk(M); throw e; } if (i > 4) throw new Error('连接暂时中断，刷新后可继续查看回答。'); }
      if (task) {
        on.stage?.(task.stage);
        if (task.status === 'completed') { forgetAsk(M); return task.result; }
        if (task.status !== 'running') { forgetAsk(M); throw new Error(task.error || '回答已停止，请重新提问。'); }
      }
      await new Promise(resolve => setTimeout(resolve, 1500));
    }
    throw new Error('任务仍在处理，刷新后可继续查看。');
  }
  const cancelAsk = id => post('/memory/ask/tasks/' + encodeURIComponent(id) + '/cancel');
  /** Max's review of an answer, which comes after it: {status: pending | accept | revise | uncertain | unavailable | revised, issues}. */
  const review = id => api('/memory/asks/' + encodeURIComponent(id) + '/review');
  /** The picture drawn for an answer: {status: pending | ready | skipped | failed, title, caption, code, can_repair}. */
  const visual = id => api('/memory/asks/' + encodeURIComponent(id) + '/visual');
  /** The browser could not run it: the server has it rewritten once and it is pending again. */
  const repairVisual = (id, errors) => post('/memory/asks/' + encodeURIComponent(id) + '/visual/repair', {errors});
  async function ask(M, {question, page, rect = null, parent = null, track = false, mode = 'auto', thread = null, translation_ref = null, translated_selection = null, revise = false}, on = {}) {
    const params = {question, page, rect, parent, track, mode, thread, translation_ref, translated_selection, revise};
    const body = {doc_id: M.live.docId, ...(M.live.variant ? {rt_page: page} : {page}), question, rect,
      model_mode: mode, parent_ask_id: parent, inherit_selection: !!parent, track_question: track, translation_ref, translated_selection,
      ...(revise ? {revise: true} : {})};
    const init = {method: 'POST', headers: json, body: JSON.stringify(body)};
    const failure = (b, status) => Object.assign(new Error(typeof b?.detail === 'string' ? b.detail : '请稍后重试（' + status + '）'), {status, code: b?.code});
    let r = await fetch('/api/memory/ask/stream', init);
    if (r.status === 405 || !r.body) {
      r = await fetch('/api/memory/ask', init);
      const b = await r.json().catch(() => null);
      if (!r.ok) throw failure(b, r.status);
      return b;
    }
    if (!r.ok) throw failure(await r.json().catch(() => null), r.status);
    const reader = r.body.getReader(), decoder = new TextDecoder();
    let buffer = '', item = null;
    try {
      for (;;) {
        const {value, done} = await reader.read();
        buffer += decoder.decode(value, {stream: !done});
        let cut;
        while ((cut = buffer.indexOf('\n\n')) >= 0) {
          const data = buffer.slice(0, cut).split('\n').filter(l => l.startsWith('data:')).map(l => l.slice(5).trim()).join('\n');
          buffer = buffer.slice(cut + 2);
          if (!data) continue;
          const ev = JSON.parse(data);
          if (ev.type === 'task') { item = {id: ev.id, params}; rememberAsk(M, item); on.task?.(ev.id); continue; }
          if (ev.type === 'done') { forgetAsk(M); return ev.result; }
          if (ev.type === 'error') { forgetAsk(M); throw failure(ev, ev.status); }
          on[ev.type]?.(ev.type === 'delta' ? ev.text : ev.stage);
        }
        if (done) break;
      }
    } catch (e) {
      if (!item || e.status) throw e;
    } finally { reader.cancel().catch(() => {}); }
    if (item) return waitAsk(M, item, on);
    throw new Error('回答中断了，请重试。');
  }
  /** A recorded answer's quotations, for its [[n]] links: those in another edition link nowhere here. */
  const quotesOf = (M, cites) => (cites || []).map(c => (c.variant || 'original') === (M.live.variant ? 'retypeset' : 'original') && c.page
    ? {...c, page: Math.max(1, Math.min(M.total, c.page))} : {n: []});
  /** The reader's answer to a self-test question in an answer: the first one is kept, {item, choice, correct}. */
  const choose = (id, item, choice) => post('/memory/asks/' + encodeURIComponent(id) + '/choice', {item, choice});
  /** Pages a recorded answer cites in this edition. */
  const citedPages = (M, cites) => [...new Set((cites || []).filter(c => (c.variant || 'original') === (M.live.variant ? 'retypeset' : 'original') && c.page)
    .map(c => Math.max(1, Math.min(M.total, c.page))))];

  // ---------- uploads ----------
  // Small files go in one request. Large ones go in pieces with progress; a dropped connection is retried, and
  // choosing the same file again after a reload continues where it stopped.
  const PIECE = 8 * 1024 * 1024, RETRY = [1, 2, 4, 8, 15, 30];
  async function api(path, init = {}) {
    const r = await fetch('/api' + path, init), data = await r.json().catch(() => ({}));
    if (!r.ok) throw Object.assign(new Error(typeof data.detail === 'string' ? data.detail : '没有完成，请稍后重试。'), {status: r.status, data});
    return data;
  }
  const post = (path, value) => api(path, {method: 'POST', ...(value ? {headers: json, body: JSON.stringify(value)} : {})});
  const resumeKey = f => `${f.name}|${f.size}|${f.lastModified}`;
  const resumable = {
    get(f) { try { return (JSON.parse(localStorage.getItem('knotera.uploads')) || {})[resumeKey(f)]; } catch { return null; } },
    set(f, id) { let all = {}; try { all = JSON.parse(localStorage.getItem('knotera.uploads')) || {}; } catch {} if (id) all[resumeKey(f)] = id; else delete all[resumeKey(f)]; try { localStorage.setItem('knotera.uploads', JSON.stringify(all)); } catch {} },
  };
  const waitOnline = seconds => new Promise(res => { const done = () => { clearTimeout(t); removeEventListener('online', done); res(); }; const t = setTimeout(done, seconds * 1000); addEventListener('online', done); });
  /** `dest`: {to: 'inbox'} or {to: 'subject', subject_id, category}. `progress(share, note)` follows the bytes. */
  async function upload(file, dest, progress = () => {}) {
    const single = () => {
      const data = new FormData(); data.append('file', file);
      if (dest.category) data.append('category', dest.category);
      return api(dest.to === 'inbox' ? '/library/inbox' : `/library/subjects/${encodeURIComponent(dest.subject_id)}/documents`, {method: 'POST', body: data});
    };
    if (file.size <= PIECE) { progress(0, ''); const r = await single(); progress(1, ''); return r; }
    let id = resumable.get(file), received = 0;
    if (id) { try { const st = await api('/uploads/' + id); if (st.size === file.size) received = st.received; else id = null; } catch { id = null; } }
    if (!id) {
      try { id = (await post('/uploads', {filename: file.name, size: file.size})).id; }
      catch (e) { if (e.status === 405) return single(); throw e; }   // servers without resumable uploads
      resumable.set(file, id);
    }
    progress(received / file.size, received ? `从 ${Math.floor(received / file.size * 100)}% 处继续` : '');
    while (received < file.size) {
      const end = Math.min(file.size, received + PIECE);
      for (let attempt = 0; ; attempt++) {
        try {
          const r = await fetch(`/api/uploads/${id}?offset=${received}`, {method: 'PUT', headers: {'Content-Type': 'application/octet-stream'}, body: file.slice(received, end)});
          const data = await r.json().catch(() => ({}));
          // 409: the server already has a different amount (a lost reply, or a resume); continue from there
          if (r.ok || r.status === 409 && typeof data.received === 'number') { received = data.received; break; }
          if (r.status === 404) { resumable.set(file, null); throw Object.assign(new Error(data.detail || '上传已过期，请重新上传。'), {final: true}); }
          if (r.status < 500) throw Object.assign(new Error(data.detail || '上传没有完成。'), {final: true});
          throw new Error('server');
        } catch (e) {
          if (e.final) throw e;
          if (attempt >= RETRY.length) throw new Error(`网络中断，已传 ${Math.floor(received / file.size * 100)}%。重新放入同一个文件可以接着传。`);
          progress(received / file.size, `网络中断，${RETRY[attempt]} 秒后重试`);
          await waitOnline(RETRY[attempt]);
        }
      }
      progress(received / file.size, '');
    }
    const result = await post(`/uploads/${id}/finish`, dest);
    resumable.set(file, null);
    return result;
  }

  // ---------- 待整理 ----------
  const inbox = {
    get: id => api('/library/inbox/' + encodeURIComponent(id)),
    start: (id, options) => post(`/library/inbox/${id}/start`, options),
    decide: (id, page, decision) => post(`/library/inbox/${id}/proofreading/${page}`, {decision}),
    decideAll: (id, decision) => post(`/library/inbox/${id}/proofreading`, {decision}),
    finishReview: id => post(`/library/inbox/${id}/finish-review`),
    confirm: (id, filing) => post(`/library/inbox/${id}/confirm`, filing),
    cancel: id => post(`/library/inbox/${id}/cancel`),
    retry: id => post(`/library/inbox/${id}/retry`),
  };
  // Usual processing for each kind of material; the last choice made for a kind wins.
  const PRESETS = {textbook: {mathpix_mode: 'all', qwen_proofread: true, make_latex: true},
    slides: {mathpix_mode: 'missing', qwen_proofread: true, make_latex: false},
    board: {mathpix_mode: 'all', qwen_proofread: true, make_latex: false},
    handout: {mathpix_mode: 'missing', qwen_proofread: true, make_latex: false},
    exercise: {mathpix_mode: 'missing', qwen_proofread: true, make_latex: false},
    notes: {mathpix_mode: 'missing', qwen_proofread: true, make_latex: false},
    other: {mathpix_mode: 'off', qwen_proofread: false, make_latex: false},
    // a captured article already has exact text: only the AI's knowledge points are worth waiting for
    article: {mathpix_mode: 'off', qwen_proofread: false, make_latex: false}};
  function presetFor(kind, mathpix) {
    let saved = null; try { saved = JSON.parse(localStorage.getItem('knotera.processing.' + kind)); } catch {}
    const preset = {...(PRESETS[kind] || PRESETS.textbook), ...(saved || {})};
    if (!mathpix) preset.mathpix_mode = 'off';
    return preset;
  }
  function rememberPreset(kind, options) { try { localStorage.setItem('knotera.processing.' + kind, JSON.stringify(options)); } catch {} }

  // ---------- managing the library ----------
  const at = id => '/library/materials/' + encodeURIComponent(id);
  const manage = {
    rename: (id, title) => api(at(id), {method: 'PATCH', headers: json, body: JSON.stringify({title})}),
    category: (id, category) => api(at(id), {method: 'PATCH', headers: json, body: JSON.stringify({category})}),
    trash: id => post(at(id) + '/trash'),
    restore: id => post(at(id) + '/restore'),
    remove: id => api(at(id), {method: 'DELETE'}),
    process: id => post(at(id) + '/process'),   // 识别整理 for a material already in a subject
    subject: name => post('/library/subjects', {name}),
  };
  /** A web article or PDF link fetched by the server into `dest` ({to: 'inbox'} or {to: 'subject', subject_id}). */
  const capture = (url, dest) => post('/library/capture', {url, ...dest});
  /** 发现: the picks with their reasons, the followed sources and the reader's settings; and changing them. */
  const discover = {
    view: () => api('/discover'),
    materials: id => post(`/discover/items/${encodeURIComponent(id)}/materials`),
    saveMaterial: (id, asset) => post(`/discover/items/${encodeURIComponent(id)}/materials/${encodeURIComponent(asset)}/capture`),
    run: () => post('/discover/run'),
    decide: (id, status) => post(`/discover/items/${encodeURIComponent(id)}`, {status}),
    settings: values => api('/discover/settings', {method: 'PUT', headers: json, body: JSON.stringify(values)}),
    follow: url => post('/discover/sources', {url}),
    source: (id, values) => api(`/discover/sources/${encodeURIComponent(id)}`, {method: 'PATCH', headers: json, body: JSON.stringify(values)}),
    unfollow: id => api(`/discover/sources/${encodeURIComponent(id)}`, {method: 'DELETE'}),
  };
  const translation = {
    source: (M, page) => api(`/documents/${encodeURIComponent(M.live.docId)}/translation-source?` + new URLSearchParams({page, variant: M.live.variant || 'original'})),
    start: (M, request) => post(`/documents/${encodeURIComponent(M.live.docId)}/translation-tasks`, {...request, variant: M.live.variant || 'original'}),
    task: id => api('/translation-tasks/'+encodeURIComponent(id)),
    cancel: id => post('/translation-tasks/'+encodeURIComponent(id)+'/cancel'),
    retry: id => post('/translation-tasks/'+encodeURIComponent(id)+'/retry'),
  };
  /** 结: a subject's knots, one knot in full, and tying, cutting, renaming and merging them. */
  const sid = sub => '/library/subjects/' + encodeURIComponent(sub.serverId) + '/knots';
  const kat = id => '/knots/' + encodeURIComponent(id);
  const knots = {
    of: sub => api(sid(sub)),
    one: id => api(kat(id)),
    tie: (sub, value) => post(sid(sub), value),   // {name, aliases, ties}; the knot that has the name already is opened
    edit: (id, value) => api(kat(id), {method: 'PATCH', headers: json, body: JSON.stringify(value)}),
    untie: id => api(kat(id), {method: 'DELETE'}),
    merge: (id, into) => post(kat(id) + '/merge', {into}),
    thread: (id, value) => post(kat(id) + '/ties', value),   // {material_id, page, quote, state: 'tied' | 'cut'}
    unthread: (id, tie) => api(kat(id) + '/ties/' + encodeURIComponent(tie), {method: 'DELETE'}),
    suggest: sub => post(sid(sub) + '/suggest'),
  };
  /** Pages whose text holds every word of `q`; null when the server has no search. */
  async function searchText(q) {
    const r = await fetch('/api/library/search?' + new URLSearchParams({q, limit: 60}));
    if (!r.ok || !(r.headers.get('content-type') || '').includes('json')) return null;
    return r.json();
  }

  return {demo, load, refresh, save, savePage, saveMark, deleteMark, trashQuestion, restoreQuestion, ask, pendingAsk, waitAsk, forgetAsk, cancelAsk, review, visual, repairVisual, settled, citedPages, quotesOf, choose, uid, upload, inbox, presetFor, rememberPreset, manage, searchText, capture, discover, translation, knots, CATEGORY};
})();
