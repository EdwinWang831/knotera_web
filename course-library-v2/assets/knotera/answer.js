/* Answer presentation: Markdown + KaTeX. Source text is never rewritten or saved back.
 * markdown-it 14.1.0 is vendored so reading does not depend on a third-party CDN. */
window.KnoteraAnswer = (() => {
  const md = window.markdownit({html: false, breaks: true, linkify: false, typographer: false});
  const esc = md.utils.escapeHtml;
  const escaped = (s, pos) => { let n = 0; while (pos > 0 && s[--pos] === '\\') n++; return n % 2 === 1; };
  function opener(s, pos) {
    for (const [open, close, display] of [['$$', '$$', true], ['\\[', '\\]', true], ['\\(', '\\)', false], ['$', '$', false]]) {
      if (s.startsWith(open, pos) && !escaped(s, pos)) {
        if (open === '$' && /\s/.test(s[pos + 1] || ' ')) return null;
        return {open, close, display};
      }
    }
    const env = s.slice(pos).match(/^\\begin\{(align\*?|aligned|gather\*?|gathered|equation\*?|cases|[bpBvV]?matrix)\}/);
    return env ? {open: env[0], close: '\\end{' + env[1] + '}', display: true, environment: true} : null;
  }
  function endOf(s, start, spec) {
    let pos = start + spec.open.length;
    while ((pos = s.indexOf(spec.close, pos)) !== -1) {
      if (!escaped(s, pos) && (spec.close !== '$' || (!/\s/.test(s[pos - 1]) && s[pos + 1] !== '$'))) return pos;
      pos += spec.close.length;
    }
    return -1;
  }
  function math(tex, display, streaming) {
    try {
      const rendered = window.katex.renderToString(tex.trim(), {displayMode: display, throwOnError: true,
        trust: false, strict: 'ignore', maxSize: 20, maxExpand: 1000});
      return `<span class="answer-math${display ? ' answer-math-block' : ''}">${rendered}</span>`;
    } catch (_) {
      // Keep an invalid expression inspectable, without red error messages or losing the rest of the answer.
      return streaming ? '' : `<code class="math-source" title="此公式暂未能排版">${esc(tex)}</code>`;
    }
  }
  md.inline.ruler.before('escape', 'answer_math', (state, silent) => {
    const start = state.pos, spec = opener(state.src, start);
    if (!spec) return false;
    const end = endOf(state.src, start, spec);
    if (end < 0 && !state.env.streaming) return false;
    if (!silent && end >= 0) {
      const token = state.push('answer_math', '', 0);
      token.content = state.src.slice(spec.environment ? start : start + spec.open.length, end + (spec.environment ? spec.close.length : 0));
      token.meta = {display: spec.display};
    }
    state.pos = end < 0 ? state.posMax : end + spec.close.length;
    return true;
  });
  md.block.ruler.before('fence', 'answer_math_block', (state, start, endLine, silent) => {
    const pos = state.bMarks[start] + state.tShift[start], spec = opener(state.src, pos);
    if (!spec?.display || state.sCount[start] - state.blkIndent >= 4) return false;
    const end = endOf(state.src, pos, spec);
    if (end < 0 && !state.env.streaming) return false;
    // A display block must end at the end of its line; mixed prose uses the inline rule.
    if (end >= 0 && /\S/.test(state.src.slice(end + spec.close.length).split('\n')[0])) return false;
    if (silent) return true;
    let next = start + 1;
    while (next < endLine && (end < 0 || state.bMarks[next] <= end)) next++;
    if (end >= 0) {
      const token = state.push('answer_math_block', '', 0);
      token.block = true;
      token.content = state.src.slice(spec.environment ? pos : pos + spec.open.length, end + (spec.environment ? spec.close.length : 0));
      token.map = [start, next];
    }
    state.line = next;
    return true;
  }, {alt: ['paragraph', 'reference', 'blockquote', 'list']});
  md.renderer.rules.answer_math = (tokens, i, options, env) => math(tokens[i].content, tokens[i].meta.display, env.streaming);
  md.renderer.rules.answer_math_block = (tokens, i, options, env) => `<div class="answer-equation">${math(tokens[i].content, true, env.streaming)}</div>\n`;
  const fence = md.renderer.rules.fence;
  md.renderer.rules.fence = (tokens, i, options, env, renderer) => {
    if (/^(?:math|latex|tex)\s*$/i.test(tokens[i].info.trim())) {
      const content = tokens[i].content.trim(), spec = opener(content, 0);
      const tex = spec && !spec.environment && content.endsWith(spec.close) ? content.slice(spec.open.length, -spec.close.length) : content;
      return `<div class="answer-equation">${math(tex, true, env.streaming)}</div>\n`;
    }
    return fence(tokens, i, options, env, renderer);
  };
  // Images in an answer are references, not automatic external requests.
  md.renderer.rules.image = (tokens, i) => `<span class="answer-image-alt">${esc(tokens[i].content || '图片')}</span>`;
  const link = md.renderer.rules.link_open || ((tokens, i, options, env, renderer) => renderer.renderToken(tokens, i, options));
  md.renderer.rules.link_open = (tokens, i, options, env, renderer) => {
    tokens[i].attrSet('target', '_blank'); tokens[i].attrSet('rel', 'noopener noreferrer');
    return link(tokens, i, options, env, renderer);
  };
  const table = md.renderer.rules.table_open;
  md.renderer.rules.table_open = (tokens, i, options, env, renderer) => '<div class="answer-table">' + (table ? table(tokens, i, options, env, renderer) : renderer.renderToken(tokens, i, options));
  md.renderer.rules.table_close = () => '</table></div>\n';

  /* Layout: the model that answers decides how its answer is laid out, writing a component between a line `::name`
   * and a line `::` where one is clearer than paragraphs. They are read here exactly as classroom/layout.py reads them,
   * and drawn by this code; nothing the model writes is run. A component that cannot be read is shown as the
   * paragraphs it contains, except a quiz question without exactly one correct option, which is left out (its key
   * would show). `[[n]]` is the n-th quotation of the answer, linked to its place in the book once verified.
   *   steps       `## conclusion` lines, each followed by its working; folded to the conclusions on request
   *   conditions  `- [x] condition —— why` met, `- [ ]` not met, `- [?]` cannot tell; titled with the theorem
   *   quiz        `? question`, `- [ ]` / `- [x]` options, `> explanation`; answered once, the answer kept
   *   next        `- question`: follow-ups to ask with one press, under the latest answer */
  const OPEN = /^::(steps|conditions|quiz|next)(?:\s+(.*))?$/, STEP = /^#{2,4}\s+(.+)$/, CHECK = /^[-*+]\s+\[([ xX✓√×✗?？])\]\s*(.*)$/,
    BULLET = /^(?:[-*+]|\d{1,2}[.)、])\s+(.+)$/, QUESTION = /^[?？]\s*(.+)$/, WHY = /\s*——\s*|\s+—\s+|\s+--\s+/g;
  const MARKS = {x: 'met', X: 'met', '✓': 'met', '√': 'met', ' ': 'unmet', '×': 'unmet', '✗': 'unmet', '?': 'unknown', '？': 'unknown'};
  const part = (ok, problem, parts) => ({usable: ok, problem: ok ? null : problem, ...parts});
  function outsideMath(text, re) {   // the first match not inside $…$
    re.lastIndex = 0;
    for (let m; (m = re.exec(text)); re.lastIndex += m[0].length ? 0 : 1)
      if ((text.slice(0, m.index).replace(/\\\$/g, '').split('$').length - 1) % 2 === 0) return m;
    return null;
  }
  function read(name, raw) {
    const lines = raw.map(l => l.replace(/\s+$/, ''));
    if (name === 'steps') {
      const intro = [], steps = [];
      for (const line of lines) {
        const head = line.trim().match(STEP);
        if (head) steps.push({title: head[1].trim(), body: []});
        else if (steps.length) steps.at(-1).body.push(line);
        else intro.push(line);
      }
      return part(steps.length >= 2, '少于两步', {intro: intro.join('\n').trim(), steps: steps.map(s => ({...s, body: s.body.join('\n').trim()}))});
    }
    if (name === 'conditions') {
      const intro = [], items = [];
      for (const line of lines) {
        const item = line.trim().match(CHECK);
        if (item) {
          let text = item[2].trim(), why = '';
          const cut = outsideMath(text, WHY);
          if (cut) { why = text.slice(cut.index + cut[0].length).trim(); text = text.slice(0, cut.index).trim(); }
          items.push({state: MARKS[item[1]], text, why});
        } else if (items.length && line.trim()) items.at(-1).why = (items.at(-1).why + '\n' + line.trim()).trim();
        else if (!items.length) intro.push(line);
      }
      const kept = items.filter(i => i.text);
      return part(kept.length > 0, '没有条件', {intro: intro.join('\n').trim(), items: kept});
    }
    if (name === 'quiz') {
      const questions = [], problems = [];
      for (const line of lines) {
        const bare = line.trim(), asked = bare.match(QUESTION), option = bare.match(CHECK), q = questions.at(-1);
        if (asked) questions.push({text: asked[1].trim(), options: [], explain: []});
        else if (!q) continue;
        else if (option) q.options.push({text: option[2].trim(), correct: MARKS[option[1]] === 'met'});
        else if (bare.startsWith('>')) q.explain.push(bare.slice(1).trim());
        else if (bare) { if (q.explain.length) q.explain.push(bare); else if (q.options.length) q.options.at(-1).text += ' ' + bare; else q.text += ' ' + bare; }
      }
      const kept = [];
      questions.forEach((q, index) => {
        const right = q.options.map((o, j) => o.correct ? j : -1).filter(j => j >= 0);
        if (!q.text || q.options.length < 2 || q.options.length > 6 || right.length !== 1 || !q.options.every(o => o.text)) { problems.push(`第 ${index + 1} 题不是两到六个选项、恰好一个正确`); return; }
        kept.push({index, text: q.text, options: q.options.map(o => o.text), answer: right[0], explain: q.explain.join('\n').trim()});
      });
      return {usable: kept.length > 0, problem: problems.join('；') || (kept.length ? null : '没有题目'), questions: kept};
    }
    if (name === 'next') {
      const items = lines.map(l => l.trim().match(BULLET)).filter(Boolean).map(m => m[1].trim()).filter(t => [...t].length <= 60).slice(0, 4);
      return part(items.length > 0, '没有问题', {items});
    }
    return part(false, '不认识的组件', {});
  }
  /** The components of an answer, in order, as classroom/layout.py's blocks: {name, title, lines, closed}. */
  function blocks(text) {
    const found = []; let current = null;
    for (const line of String(text ?? '').split('\n')) {
      const bare = line.trim();
      if (!current) { const m = bare.match(OPEN); if (m) found.push(current = {name: m[1], title: (m[2] || '').trim(), lines: [], closed: false}); }
      else if (bare === '::') { current.closed = true; current = null; }
      else current.lines.push(line);
    }
    return found;
  }
  md.block.ruler.before('fence', 'answer_component', (state, start, endLine, silent) => {
    if (state.env.nested || state.sCount[start] - state.blkIndent >= 4) return false;
    const line = l => state.src.slice(state.bMarks[l] + state.tShift[l], state.eMarks[l]);
    const open = line(start).trim().match(OPEN);
    if (!open) return false;
    if (silent) return true;
    let next = start + 1;
    while (next < endLine && line(next).trim() !== '::') next++;
    const lines = [];
    for (let l = start + 1; l < next; l++) lines.push(state.src.slice(state.bMarks[l], state.eMarks[l]));
    const token = state.push('answer_component', '', 0);
    token.block = true; token.map = [start, Math.min(next + 1, endLine)];
    token.meta = {name: open[1], title: (open[2] || '').trim(), lines, closed: next < endLine};
    state.line = Math.min(next + 1, endLine);
    return true;
  }, {alt: ['paragraph', 'reference', 'blockquote', 'list']});
  md.inline.ruler.before('link', 'answer_ref', (state, silent) => {
    const m = state.src.slice(state.pos, state.pos + 7).match(/^\[\[(\d{1,2})\]\]/);
    if (!m) return false;
    if (!silent) state.push('answer_ref', '', 0).meta = {n: +m[1]};
    state.pos += m[0].length;
    return true;
  });
  md.renderer.rules.answer_ref = (tokens, i, options, env) => {
    const n = tokens[i].meta.n, quotes = env.state?.quotes;
    if (env.plainRefs) return '';   // inside a button: no button in it
    if (env.streaming && !quotes) return `<sup class="aref wait">${n}</sup>`;
    const at = (quotes || []).findIndex(q => (q.n || []).includes(n));
    // a quotation that did not match the book word for word is not linked, and not mentioned
    return at < 0 ? '' : `<button type="button" class="aref" data-quote="${at}" title="${esc(quotes[at].quote || '')}">第 ${quotes[at].page} 页</button>`;
  };
  const LABEL = {met: ['✓', '满足'], unmet: ['×', '不满足'], unknown: ['?', '无法判断']};
  md.renderer.rules.answer_component = (tokens, i, options, env) => {
    const {name, title, lines, closed} = tokens[i].meta, sub = {...env, nested: true}, st = env.state || {};
    const k = name === 'quiz' ? (env.quizzes = (env.quizzes ?? -1) + 1) : (env.blocks = (env.blocks ?? -1) + 1);
    const inline = s => md.renderInline(s, sub), label = s => md.renderInline(s, {...sub, plainRefs: true}), block = s => md.render(s, sub);
    const p = read(name, lines), key = `${name}${k}`, writing = env.streaming && !closed;
    const WAIT = '<div class="lay quiz"><p class="laywait">正在出题…</p></div>\n';
    if (name === 'quiz' && (writing || !p.usable)) return writing ? WAIT : '';
    // next: only under the latest finished answer, where asking one continues the conversation
    if (name === 'next' && (env.streaming || !st.last)) return '';
    // while it is being written, a component shows as soon as its first step or condition has
    if (!p.usable && !(writing && (p.steps?.length || p.items?.length))) return writing ? '' : block(lines.join('\n'));
    if (name === 'steps') {
      const folded = st.folded?.has(key);
      return `<div class="lay steps${folded ? ' folded' : ''}" data-lay="${key}"><div class="layhead"><span>推导 · ${p.steps.length} 步</span><button type="button" data-fold="${key}">${folded ? '展开推导' : '只看结论'}</button></div>`
        + (p.intro ? block(p.intro) : '')
        + `<ol>${p.steps.map((s, j) => `<li class="step${st.folded?.has(key + '.' + j) ? ' closed' : ''}"><div class="stephead" role="button" tabindex="0" data-step="${key}.${j}"><span class="no">${j + 1}</span><span class="st">${inline(s.title)}</span></div><div class="stepbody">${s.body ? block(s.body) : ''}</div></li>`).join('')}</ol></div>\n`;
    }
    if (name === 'conditions') {
      const count = s => p.items.filter(x => x.state === s).length;
      const tally = ['met', 'unmet', 'unknown'].filter(count).map(s => `${count(s)} 条${LABEL[s][1]}`).join(' · ');
      return `<div class="lay conds" data-lay="${key}"><div class="layhead"><span>条件核对${title ? ' · ' + inline(title) : ''}</span><small>${tally}</small></div>`
        + (p.intro ? block(p.intro) : '')
        + `<ul>${p.items.map(x => `<li class="cond ${x.state}"><span class="cmk" title="${LABEL[x.state][1]}" aria-label="${LABEL[x.state][1]}">${LABEL[x.state][0]}</span><div><div class="ct">${inline(x.text)}</div>${x.why ? `<div class="cw">${inline(x.why)}</div>` : ''}</div></li>`).join('')}</ul></div>\n`;
    }
    if (name === 'quiz') {
      if (writing) return '<div class="lay quiz"><p class="laywait">正在出题…</p></div>\n';
      const picks = st.choices || {}, letter = j => String.fromCharCode(65 + j);
      const qs = p.questions.map(q => {
        const item = `${k}.${q.index}`, chose = picks[item], done = Number.isInteger(chose), right = chose === q.answer;
        const opts = q.options.map((o, j) => `<button type="button" class="qopt${done && j === q.answer ? ' right' : ''}${done && j === chose && !right ? ' wrong' : ''}" data-choice="${j}"${done || env.streaming || !st.answerable ? ' disabled' : ''}><b>${letter(j)}</b><span>${label(o)}</span></button>`).join('');
        const after = !done ? '' : `<div class="qexp ${right ? 'ok' : 'no'}"><b>${right ? '答对了。' : `正确答案是 ${letter(q.answer)}。`}</b>${q.explain ? block(q.explain) : ''}`
          + (!right && st.last ? `<button type="button" class="qwhy" data-why="${esc(`自测题「${q.text}」我选了 ${letter(chose)}（${q.options[chose]}），为什么不对？`)}">问问为什么</button>` : '') + '</div>';
        return `<div class="qz" data-item="${item}"><div class="qq">${p.questions.length > 1 ? `<span class="no">${p.questions.indexOf(q) + 1}</span>` : ''}${inline(q.text)}</div><div class="qopts">${opts}</div>${after}</div>`;
      }).join('');
      const all = p.questions.every(q => picks[`${k}.${q.index}`] === q.answer);
      return `<div class="lay quiz" data-lay="${key}"><div class="layhead"><span>自测</span><small>选一个答案，答完显示解析</small></div>${qs}`
        + (all && st.settle ? '<div class="qall">都答对了。<button type="button" data-settle>标为弄懂了</button></div>' : '') + '</div>\n';
    }
    return `<div class="lay next" data-lay="${key}">${p.items.map(q => `<button type="button" class="nextq" data-next="${esc(q)}">${label(q)}</button>`).join('')}</div>\n`;
  };
  /** An answer as plain prose, for an excerpt or a search: the components' markers and quiz keys left out. */
  function plain(text) {
    const out = [];
    let inside = null;
    for (const line of String(text ?? '').split('\n')) {
      const bare = line.trim(), open = !inside && bare.match(OPEN);
      if (open) { inside = open[1]; out.push('', ...(open[2] ? [open[2]] : [])); continue; }   // a component starts a paragraph
      if (inside && bare === '::') { inside = null; out.push(''); continue; }
      if (inside === 'quiz' || inside === 'next') continue;
      out.push(inside ? line.replace(/^\s*#{2,4}\s+/, '').replace(/^\s*[-*+]\s+\[.\]\s*/, '') : line);
    }
    return out.join('\n').replace(/[ \t]*\[\[\d{1,2}\]\]/g, '').replace(/\n{3,}/g, '\n\n').trim();
  }
  /** `state`: {quotes (the answer's verified quotations, for [[n]]), choices ({item: option} answered), folded (Set of
   *  folded steps), answerable (a quiz can be answered), last (the latest turn: next questions), settle (a question
   *  mark not yet understood: offer to mark it)}. */
  // Render the first meaningful block without cutting Markdown or math source in half.
  // The two-line preview is clipped by CSS; equations remain complete parsing units.
  // It reads the answer as plain prose, so layout markers and quiz keys never show in it.
  function preview(text) {
    const blocks = md.parse(plain(text), {streaming: true});
    for (const block of blocks) {
      if (block.type === 'inline') {
        const html = (block.children || []).map(t => {
          if (t.type === 'answer_math') return math(t.content, false, true) || '〔公式〕';
          if (t.type === 'softbreak' || t.type === 'hardbreak') return ' ';
          if (['text', 'code_inline', 'image'].includes(t.type)) return esc(t.content);
          return '';   // no block chrome or interactive links inside the preview button
        }).join('');
        if (html.trim()) return html;
      }
      if (block.type === 'answer_math_block') return math(block.content, false, true) || '〔公式〕';
      if (block.type === 'fence' || block.type === 'code_block') {
        if (/^(?:math|latex|tex)\s*$/i.test(block.info?.trim() || '')) {
          const content = block.content.trim(), spec = opener(content, 0);
          const tex = spec && !spec.environment && content.endsWith(spec.close) ? content.slice(spec.open.length, -spec.close.length) : content;
          return math(tex, false, true) || '〔公式〕';
        }
        return '代码片段，展开查看';
      }
    }
    return '展开查看回答';
  }
  return {render: (text, streaming = false, state = null) => md.render(String(text ?? ''), {streaming, state}), blocks, read, plain, preview};
})();
