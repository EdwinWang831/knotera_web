/* Translation persists independently; explicit explanation actions open grounded questions. */
window.KnoteraTranslation = {
  create({material, currentPage, live, escape: esc, answer, render, locate, toast, select, clearSelection, askTranslation}) {
    const states = new Map();
    let selecting = false;
    const state = (m = material()) => {
      if (!states.has(m.id)) states.set(m.id, {view: 'notes', result: null, busy: false, error: '', request: null, task: null, watching:false, restored:false});
      return states.get(m.id);
    };
    const selection = window.KnoteraSelection.create({material,currentPage,enabled:()=>selecting,source:live.translation.source,select,clear:clearSelection,toast});
    const tabs = () => material().live ? `<nav class="translation-tabs" aria-label="右侧视图"><button type="button" data-translation-view="notes" aria-pressed="${state().view === 'notes'}">批注</button><button type="button" data-translation-view="translation" aria-pressed="${state().view === 'translation'}">译文</button></nav>` : '';
    function renderView() {
      const s = state(), result = s.result;
      return `<header class="yhead"><b>${result ? `第 ${result.page} 页${result.selection ? '选区' : ''}` : '翻译'}</b>${tabs()}</header>`
        + `<section class="translation-pane"><div class="translation-actions"><span>译为简体中文</span><button type="button" data-translate-page ${s.busy ? 'disabled' : ''}>翻译第 ${currentPage()} 页</button></div>`
        + `<div class="translation-scroll" tabindex="0" aria-label="译文">${s.busy ? `<p class="translation-status" role="status">${result?.total ? `已完成 ${result.completed}/${result.total} 段` : '正在排队或读取原文…'} <button type="button" data-translate-cancel>取消</button></p>` : ''}`
        + (s.error ? `<p class="translation-status" role="alert">${esc(s.error)}</p><button type="button" data-translate-retry>重试翻译</button>` : '')
        + (result ? `${result.warnings.map(w => `<p class="translation-status">${esc(w)}</p>`).join('')}${result.cached ? '<p class="translation-status">已载入保存的译文</p>' : ''}`
          + result.blocks.map((b,i) => `<article class="translation-block"><div class="translation-block-head"><span>${b.kind==='table'?'表格':b.kind==='footnote'?'脚注':`第 ${b.id.replace(/^b/,'')} 段`}</span><button type="button" data-translation-locate="${i}">定位原文</button></div><div class="atext" data-translated-block="${i}">${answer(b.translation)}</div><div class="translation-ask"><button type="button" data-translation-ask="${i}" data-action="explain">解释</button><button type="button" data-translation-ask="${i}" data-action="terms">解释术语</button><button type="button" data-translation-ask="${i}" data-action="wording">为什么这样翻译</button></div><details><summary>查看原文</summary><p class="translation-original">${esc(b.source)}</p></details></article>`).join('')
          : !s.busy && !s.error ? '<p class="empty">翻译当前页，或在左侧框选一段后点「翻译」。译文按原文段落排列。</p>' : '')
        + (result?.adjacent_context?.length ? `<details class="translation-context"><summary>跨页上下文（原文）</summary>${result.adjacent_context.map(c=>`<p>第 ${c.page} 页</p><p class="translation-original">${esc(c.text)}</p>`).join('')}</details>` : '') + '</div></section>';
    }
    const key = m => 'knotera.translation.'+m.id;
    const save = (m,s) => { try { localStorage.setItem(key(m),JSON.stringify({id:s.task,request:s.request})); } catch {} };
    function paint(m,s) {
      if (material()!==m || s.view!=='translation') return;
      const selected=window.getSelection();
      if(selected&&!selected.isCollapsed&&document.querySelector('.translation-pane')?.contains(selected.anchorNode)){s.deferred=true;return;}
      s.deferred=false;
      const top=document.querySelector('.translation-scroll')?.scrollTop||0;
      render(); const box=document.querySelector('.translation-scroll');if(box)box.scrollTop=top;
    }
    async function watch(m,s) {
      if(s.watching || !s.task)return; s.watching=true;
      try {
        for(let i=0;i<1200;i++) {
          const task=await live.translation.task(s.task);
          s.result=task.result;s.request=task.request;s.busy=['running','queued'].includes(task.status);
          s.error=task.error || (task.status==='cancelled'?'已停止，已完成的段落已保存。':'');
          paint(m,s); if(!s.busy)break;
          await new Promise(r=>setTimeout(r,1200));
        }
      } catch(e){s.error=e.message+' 刷新或重试可继续查看。';s.busy=false;paint(m,s);}
      finally{s.watching=false;}
    }
    async function translate(page, rect = null, text = null, retry=false) {
      const m=material(),s=state(m);if(!m.live||s.busy)return;
      s.view='translation';s.request={page,rect,text};s.busy=true;s.error='';
      if(!retry)s.result=null;paint(m,s);
      try {
        const task=retry&&s.task?await live.translation.retry(s.task):await live.translation.start(m,s.request);
        s.task=task.id;save(m,s);await watch(m,s);
      }catch(e){s.error=e.message;s.busy=false;paint(m,s);}
    }
    function notes() { state().view = 'notes'; }
    function controls() {
      return material().live ? `<button type="button" class="select-mode" data-select-mode aria-pressed="${selecting}" title="切换框选和选中文字">${selecting ? '选字' : '框选'} ⇄</button>` : '';
    }
    function sync() {
      const m=material(),s=state(m);
      if(m.live&&!s.restored){s.restored=true;try{const old=JSON.parse(localStorage.getItem(key(m))||'null');if(old?.id){s.task=old.id;s.request=old.request;watch(m,s);}}catch{}}

      document.querySelectorAll('[data-select-mode]').forEach(b => { b.textContent = `${selecting ? '选字' : '框选'} ⇄`; b.setAttribute('aria-pressed',String(selecting)); });
      const b = document.querySelector('[data-translate-page]'); if (b) b.textContent = `翻译第 ${currentPage()} 页`;
      selection.sync();
    }
    document.addEventListener('selectionchange',()=>{const s=state();if(s.deferred&&window.getSelection()?.isCollapsed)paint(material(),s);});
    document.addEventListener('click', e => {
      const b = e.target.closest('button'); if (!b) return;
      if (b.dataset.translationView) { state().view = b.dataset.translationView; render(); }
      else if (b.hasAttribute('data-translate-page')) translate(currentPage());
      else if (b.hasAttribute('data-translate-retry')) { const r = state().request; if (r) translate(r.page,r.rect,r.text,true); }
      else if (b.hasAttribute('data-translate-cancel')) { if(state().task)live.translation.cancel(state().task).catch(e=>toast(e.message)); }
      else if (b.dataset.translationAsk !== undefined) { const s=state(),block=s.result?.blocks[+b.dataset.translationAsk]; if(block)askTranslation(s.result,block,b.dataset.action,s.selected?.index===+b.dataset.translationAsk?s.selected.text:''); }
      else if (b.dataset.translationLocate !== undefined) {
        const result = state().result, block = result?.blocks[+b.dataset.translationLocate];
        if (block) locate(result.page,block.rect);
      } else if (b.hasAttribute('data-select-mode')) { selecting = !selecting; selection.toggle(); sync(); }
    });
    document.addEventListener('pointerup', e => {
      const translated=e.target.closest('[data-translated-block]');
      if(translated){let text=window.getSelection()?.toString().trim()||'';const index=+translated.dataset.translatedBlock,original=state().result?.blocks[index]?.translation||'';const norm=t=>t.replace(/\s+|[*_`#]/g,'');if(text&&!norm(original).includes(norm(text))){text='';toast('所选公式包含渲染符号，将结合整段原文解释。');}state().selected={index,text};return;}

    });
    return {beforeLayout:selection.snapshot, tabs, renderView, translate, controls, sync, notes, isTranslation: () => state().view === 'translation', selecting: () => selecting};
  }
};
