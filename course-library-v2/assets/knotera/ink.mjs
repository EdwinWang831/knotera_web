import {HOBBY_RENDERER, strokeGeometry} from './ink-geometry.mjs';

const NS = 'http://www.w3.org/2000/svg';
const COLORS = ['#243b80', '#b42318', '#15803d', '#202124', '#f5b800'];
const uid = () => crypto.randomUUID();
const clamp = n => Math.max(0, Math.min(1, n));
const emptyEdit = () => ({operation_id: uid(), add: [], remove: []});
const applyEdit = (strokes, op) => {
  const map = new Map(strokes.map(s => [s.id, s]));
  op.remove.forEach(id => map.delete(id)); op.add.forEach(s => map.set(s.id, s));
  return [...map.values()];
};

export function controls() {
  return `<button type="button" data-ink-toggle aria-pressed="false">手写</button>
    <div class="ink-tools" hidden role="group" aria-label="手写工具">
    <button type="button" data-ink-tool="pen" aria-pressed="true">笔</button>
    <button type="button" data-ink-tool="highlighter" aria-pressed="false">荧光笔</button>
    <button type="button" data-ink-tool="eraser" aria-pressed="false">橡皮擦</button>
    <label>颜色<select data-ink-color aria-label="笔迹颜色">${COLORS.map((c,i)=>`<option value="${c}">${['蓝','红','绿','黑','黄'][i]}</option>`).join('')}</select></label>
    <label>粗细<select data-ink-width aria-label="笔迹粗细"><option value="0.002">细</option><option value="0.004" selected>中</option><option value="0.008">粗</option></select></label>
    <button type="button" data-ink-undo disabled>撤销</button><button type="button" data-ink-redo disabled>重做</button>
    <span class="ink-status" role="status" aria-live="polite">Apple Pencil 写字 · 手指滚动</span>
    <button type="button" data-ink-retry hidden>重试保存</button></div>`;
}

export function create({material, writable, page}) {
  const states = new Map(), observed = new Set();
  let enabled = false, tool = 'pen', color = COLORS[0], width = .004, drag = null, touch = null;
  let palmUntil = 0, scheduled = false, message = '', timer = null, current = null;
  const surfaceSelector = '#src .dpage .pg, #src .dpage .pgc, #outer .dpage .pg, #outer .dpage .pgc';
  const surfaces = () => [...document.querySelectorAll(surfaceSelector)];
  const storageKey = s => `knotera.ink.pending:${s.key}`;
  function state() {
    const m = material(); if (!m.live || m.empty) return null;
    const key = `${m.live.docId}:${m.live.variant || 'original'}`;
    if (!states.has(key)) {
      const s = {key, doc: m.live.docId, variant: m.live.variant || 'original', pages: new Map(), pending: [], undo: [], redo: [], saving: false, retry: 1000};
      try { const value = JSON.parse(localStorage.getItem(storageKey(s)) || '[]'); if (Array.isArray(value)) s.pending = value; } catch {}
      states.set(key, s);
    }
    return states.get(key);
  }
  const url = (s,n) => `/api/documents/${encodeURIComponent(s.doc)}/ink/${n}?variant=${encodeURIComponent(s.variant)}`;
  function pg(s,n) { if (!s.pages.has(n)) s.pages.set(n,{strokes:[],loaded:false,loading:false}); return s.pages.get(n); }
  function persist(s) {
    try { if (s.pending.length) localStorage.setItem(storageKey(s),JSON.stringify(s.pending)); else localStorage.removeItem(storageKey(s)); }
    catch { message = '本地备份空间不足，请保持页面打开直至保存成功'; }
  }
  function status() {
    const s = state();
    document.querySelectorAll('[data-ink-toggle]').forEach(el=>{el.disabled=!s;el.setAttribute('aria-pressed',String(enabled));});
    document.querySelectorAll('.ink-tools').forEach(el=>el.hidden=!enabled);
    document.querySelectorAll('[data-ink-tool]').forEach(el=>el.setAttribute('aria-pressed',String(tool===el.dataset.inkTool)));
    document.querySelectorAll('[data-ink-color]').forEach(el=>el.value=color);
    document.querySelectorAll('[data-ink-width]').forEach(el=>el.value=String(width));
    document.querySelectorAll('[data-ink-undo]').forEach(el=>el.disabled=!!drag||!s?.undo.length);
    document.querySelectorAll('[data-ink-redo]').forEach(el=>el.disabled=!!drag||!s?.redo.length);
    const loadFailed=s&&[...s.pages.values()].some(p=>p.error);
    document.querySelectorAll('[data-ink-retry]').forEach(el=>el.hidden=(!s?.pending.length&&!loadFailed)||s?.saving);
    document.querySelectorAll('.ink-status').forEach(el=>el.textContent=message||(s?.pending.length?'笔迹尚未保存，请保持页面打开':'笔迹已保存 · Apple Pencil 写字，手指滚动'));
    surfaces().forEach(el=>el.classList.toggle('ink-enabled',enabled&&writable()));
    document.querySelectorAll('#src .scroller,#outer .scroller').forEach(el=>el.classList.toggle('ink-scroller',enabled&&writable()));
  }
  async function flush(s) {
    if (s.saving || !s.pending.length) return;
    s.saving=true; status();
    try {
      while (s.pending.length) {
        const {n,op}=s.pending[0];
        const r=await fetch(url(s,n),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(op)});
        if (!r.ok) { if(r.status===413)s.blocked=n;const error=await r.json().catch(()=>({})); throw Error(error.detail||'保存失败，请检查网络后重试'); }
        const data=await r.json(); s.pending.shift();
        const p=pg(s,n); p.strokes=data.strokes;
        for(const edit of s.pending.filter(e=>e.n===n))p.strokes=applyEdit(p.strokes,edit.op);
        persist(s); paintPage(s,n); s.retry=1000;s.blocked=undefined; message='';
      }
    } catch(e) {
      message=e.message+'；笔迹已保留，正在等待重试';
      clearTimeout(s.timer); s.timer=setTimeout(()=>flush(s),s.retry); s.retry=Math.min(30000,s.retry*2);
    } finally {s.saving=false;status();}
  }
  async function load(s,n) {
    const p=pg(s,n); if(p.loaded||p.loading)return;
    p.loading=true;p.error=false;
    try {
      const r=await fetch(url(s,n));if(!r.ok)throw Error('暂时无法载入笔迹，请检查网络');
      const data=await r.json();p.strokes=data.strokes;
      for(const edit of s.pending.filter(e=>e.n===n))p.strokes=applyEdit(p.strokes,edit.op);
      p.loaded=true;message='';paintPage(s,n);flush(s);
    } catch(e) {p.error=true;message=e.message;} finally {p.loading=false;status();}
  }
  function geometry(el) { const w=1000, h=1000*el.clientHeight/el.clientWidth;return {w,h}; }
  const geometryCache = new WeakMap();
  function shapeFor(stroke,el) {
    const {h}=geometry(el),cached=geometryCache.get(stroke);
    if(stroke!==drag?.stroke&&cached?.h===h)return cached.shape;
    const shape=strokeGeometry(stroke,h,stroke!==drag?.stroke);
    if(stroke!==drag?.stroke)geometryCache.set(stroke,{h,shape});
    return shape;
  }
  function paint(el,p) {
    const svg=el.querySelector(':scope > .ink-layer');if(!svg)return;
    const {w,h}=geometry(el);if(!Number.isFinite(h)||!h)return;
    svg.setAttribute('viewBox',`0 0 ${w} ${h}`);svg.replaceChildren();
    for(const stroke of p.strokes){
      const node=document.createElementNS(NS,'path');node.dataset.stroke=stroke.id;
      node.setAttribute('d',shapeFor(stroke,el).path);node.setAttribute('fill',stroke.color);
      node.setAttribute('opacity',stroke.tool==='highlighter'?'0.28':'1');svg.append(node);
    }
    if(drag?.stroke && drag.s===current && drag.n===+el.closest('.dpage').dataset.page){
      const node=document.createElementNS(NS,'path');node.classList.add('ink-preview');
      node.setAttribute('d',shapeFor(drag.stroke,el).path);node.setAttribute('fill',drag.stroke.color);
      node.setAttribute('opacity',drag.stroke.tool==='highlighter'?'0.28':'1');svg.append(node);
    }
  }
  function paintPage(s,n) { if(s!==state())return;for(const el of surfaces())if(+el.closest('.dpage').dataset.page===n)paint(el,pg(s,n)); }
  function mount() {
    scheduled=false;const s=state();if(!s)return;
    for(const el of observed)if(!el.isConnected){intersection.unobserve(el);resize.unobserve(el);observed.delete(el);}
    if(current!==s){finish(false);enabled=false;current=s;message='';}
    for(const el of surfaces()){
      if(!el.querySelector(':scope > .ink-layer')){const svg=document.createElementNS(NS,'svg');svg.classList.add('ink-layer');svg.setAttribute('aria-hidden','true');el.append(svg);}
      const n=+el.closest('.dpage').dataset.page;paint(el,pg(s,n));
      if(!observed.has(el)){observed.add(el);intersection.observe(el);resize.observe(el);}
    }
    status();
  }
  const schedule=()=>{if(!scheduled){scheduled=true;requestAnimationFrame(mount);}};
  const intersection=new IntersectionObserver(entries=>{
    const s=state();if(!s)return;
    for(const e of entries)if(e.isIntersecting)load(s,+e.target.closest('.dpage').dataset.page);
  });
  const resize=new ResizeObserver(entries=>{const s=state();if(s)for(const e of entries)paint(e.target,pg(s,+e.target.closest('.dpage').dataset.page));});
  const observer=new MutationObserver(records=>{
    if(records.some(r=>!r.target.closest?.('.ink-layer')&&[...r.addedNodes,...r.removedNodes].some(n=>n.nodeType===1&&!n.classList?.contains('ink-layer'))))schedule();
  });observer.observe(document.body,{childList:true,subtree:true});
  function commit(s,n,op,history=true,removed=[]) {
    const p=pg(s,n);p.strokes=applyEdit(p.strokes,op);
    if(history){s.undo.push({n,forward:op,back:{...emptyEdit(),add:removed,remove:op.add.map(v=>v.id)}});s.undo=s.undo.slice(-100);s.redo=[];}
    s.pending.push({n,op});
    // A confirmed quota rejection wrote nothing. Combine subsequent erase/undo
    // with that rejected edit so the queue can recover without discarding ink.
    if(s.blocked===n&&s.pending[0]?.n===n){
      let count=0,add=[],remove=new Set();
      while(s.pending[count]?.n===n){const next=s.pending[count++].op;add=applyEdit(add,next);next.remove.forEach(id=>remove.add(id));}
      add.forEach(stroke=>remove.delete(stroke.id));
      if(count>1&&add.length<=64&&remove.size<=512){s.pending.splice(0,count,{n,op:{operation_id:uid(),add,remove:[...remove]}});s.blocked=undefined;}
    }
    persist(s);paintPage(s,n);status();flush(s);
  }
  function point(e,el) {
    const r=el.getBoundingClientRect();return {x:clamp((e.clientX-r.left)/r.width),y:clamp((e.clientY-r.top)/r.height),pressure:e.pointerType==='pen'?clamp(e.pressure||.05):.5};
  }
  function erase(e) {
    const d=drag,p=pg(d.s,d.n),r=d.el.getBoundingClientRect(),at=point(e,d.el),radius=12;
    const distance=(a,b)=>{
      const x=(at.x-a.x)*r.width,y=(at.y-a.y)*r.height,dx=(b.x-a.x)*r.width,dy=(b.y-a.y)*r.height;
      const t=clamp((x*dx+y*dy)/(dx*dx+dy*dy||1));return Math.hypot(x-t*dx,y-t*dy);
    };
    for(const stroke of p.strokes){
      const shape=shapeFor(stroke,d.el),{h}=geometry(d.el);
      const points=shape.center?shape.center.map(p=>({x:p.x/1000,y:p.y/h})):stroke.points;
      const pressureScale=stroke.renderer===HOBBY_RENDERER&&stroke.tool==='pen'?1.6:1;
      const margin=radius+stroke.width*Math.min(r.width,r.height)*pressureScale/2;
      if(points.some((pt,i)=>distance(pt,points[i+1]||pt)<=margin))d.removed.set(stroke.id,stroke);
    }
    p.strokes=p.strokes.filter(s=>!d.removed.has(s.id));paintPage(d.s,d.n);
  }
  function finish(save=true) {
    const d=drag;if(!d)return;drag=null;
    try{if(d.el.hasPointerCapture(d.id))d.el.releasePointerCapture(d.id);}catch{}
    if(save){const op=emptyEdit();if(d.stroke)op.add=[d.stroke];else op.remove=[...d.removed.keys()];if(op.add.length||op.remove.length)commit(d.s,d.n,op,true,[...d.removed.values()]);}
    else {pg(d.s,d.n).strokes=applyEdit(pg(d.s,d.n).strokes,{add:[...d.removed.values()],remove:[]});paintPage(d.s,d.n);}
    palmUntil=performance.now()+650;status();
  }
  function start(e) {
    if(!enabled||!writable()||e.button)return;
    const el=e.target.closest(surfaceSelector)||(e.pointerType==='touch'?e.target.closest('#src .scroller,#outer .scroller'):null);if(!el)return;
    e.preventDefault();e.stopImmediatePropagation();
    if(e.pointerType==='touch'){
      if(drag||performance.now()<palmUntil||touch||!e.isPrimary)return;
      const sc=el.closest('.scroller');if(sc){touch={id:e.pointerId,sc,x:e.clientX,y:e.clientY,top:sc.scrollTop,left:sc.scrollLeft};el.setPointerCapture(e.pointerId);}return;
    }
    if(drag)return;touch=null;
    const s=state(),n=+el.closest('.dpage').dataset.page,p=pg(s,n);
    if(!p.loaded){message='正在载入这一页的笔迹，请稍后落笔';load(s,n);status();return;}
    drag={id:e.pointerId,s,n,el,removed:new Map(),stroke:tool==='eraser'?null:{id:uid(),renderer:HOBBY_RENDERER,tool,color,width:tool==='highlighter'?Math.max(.018,width):width,points:[point(e,el)]}};
    el.setPointerCapture(e.pointerId);if(!drag.stroke)erase(e);else paintPage(s,n);status();
  }
  function move(e) {
    if(touch?.id===e.pointerId){e.preventDefault();e.stopImmediatePropagation();if(!drag&&performance.now()>=palmUntil){touch.sc.scrollTop=touch.top-(e.clientY-touch.y);touch.sc.scrollLeft=touch.left-(e.clientX-touch.x);}return;}
    if(drag?.id!==e.pointerId)return;
    e.preventDefault();e.stopImmediatePropagation();
    if(!drag.stroke){erase(e);return;}
    const samples=e.getCoalescedEvents?.()||[],events=samples.length?samples:[e];
    for(const ev of events){const pt=point(ev,drag.el),last=drag.stroke.points.at(-1);if(Math.hypot(pt.x-last.x,pt.y-last.y)>.0003||Math.abs(pt.pressure-last.pressure)>.03)drag.stroke.points.push(pt);}
    paintPage(drag.s,drag.n);
    // Bound one stroke before it reaches the server's per-stroke limit.
    if(drag.stroke.points.length>=8000)finish();
  }
  document.addEventListener('pointerdown',start,true);document.addEventListener('pointermove',move,true);
  const end=e=>{if(touch?.id===e.pointerId){touch=null;e.preventDefault();e.stopImmediatePropagation();}if(drag?.id===e.pointerId){e.preventDefault();e.stopImmediatePropagation();finish(e.type==='pointerup');}};
  for(const name of ['pointerup','pointercancel','lostpointercapture'])document.addEventListener(name,end,true);
  window.addEventListener('blur',()=>{touch=null;finish(false);});
  document.addEventListener('click',e=>{
    const b=e.target.closest('[data-ink-toggle],[data-ink-tool],[data-ink-undo],[data-ink-redo],[data-ink-retry]');if(!b)return;
    e.preventDefault();e.stopPropagation();finish();
    if(b.hasAttribute('data-ink-toggle')){enabled=!enabled;message='';schedule();}
    else if(b.dataset.inkTool)tool=b.dataset.inkTool;
    else if(b.hasAttribute('data-ink-retry')){const s=state();for(const [n,p] of s.pages)if(p.error)load(s,n);flush(s);}
    else {
      const s=state(),undo=b.hasAttribute('data-ink-undo'),item=(undo?s.undo:s.redo).pop();
      if(item){commit(s,item.n,{...(undo?item.back:item.forward),operation_id:uid()},false);(undo?s.redo:s.undo).push(item);}
    }
    status();
  });
  document.addEventListener('change',e=>{if(e.target.matches('[data-ink-color]'))color=e.target.value;if(e.target.matches('[data-ink-width]'))width=+e.target.value;status();});
  window.addEventListener('online',()=>{for(const s of states.values()){for(const [n,p] of s.pages)if(p.error)load(s,n);flush(s);}});
  window.addEventListener('beforeunload',e=>{if([...states.values()].some(s=>s.pending.length)||drag){e.preventDefault();e.returnValue='';}});
  document.addEventListener('keydown',e=>{if(e.key==='Escape'&&drag){e.preventDefault();e.stopImmediatePropagation();finish(false);}},true);
  // Keep the save status in sync without rebuilding the reader DOM.
  timer=setInterval(status,1000);schedule();
  return {active:()=>enabled, sync:schedule};
}
