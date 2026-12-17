/* Native PDF text geometry; page layers survive selection, resizing and asynchronous loads. */
window.KnoteraSelection = (() => {
  const root = new URL('../../vendor/pdfjs/', document.currentScript.src).href;
  let library;
  async function pdfjs() {
    if (!Promise.withResolvers) Promise.withResolvers = () => { let resolve, reject; const promise = new Promise((a,b) => {resolve=a;reject=b;}); return {promise,resolve,reject}; };
    return library ||= import(root+'pdf.min.mjs').then(pdf => {pdf.GlobalWorkerOptions.workerSrc=root+'pdf.worker.min.mjs';return pdf;}).catch(e => {library=null;throw e;});
  }
  const element = node => node?.nodeType===1 ? node : node?.parentElement;
  const layerOf = node => element(node)?.closest('.translation-text-layer');
  const norm = text => text.normalize('NFKC').replace(/[\s\u200b\ufeff]+/g,'');
  function union(rs) { const x=Math.min(...rs.map(r=>r.x)),y=Math.min(...rs.map(r=>r.y));return {x,y,w:Math.max(...rs.map(r=>r.x+r.w))-x,h:Math.max(...rs.map(r=>r.y+r.h))-y}; }
  async function textContent(page) {
    // Safari supports readers before it supports ReadableStream async iteration.
    const reader=page.streamTextContent().getReader(),content={items:[],styles:{},lang:null};
    try{for(;;){const {done,value}=await reader.read();if(done)break;content.items.push(...value.items);Object.assign(content.styles,value.styles);content.lang ||= value.lang;}}
    finally{reader.releaseLock();}
    return content;
  }
  function create({material,currentPage,enabled,source,select,clear,toast}) {
    const entries=new Map(), pages=new Map();
    let bookKey='', loading=null, version=0, dragging=false, timer=0, restore=null, notified=new Set(), drag=null, scrollFrame=0;
    function reset() {
      endDrag();dragging=false;version++; for(const e of entries.values()){e.observer?.disconnect();e.renderer?.cancel();e.layer.remove();}
      entries.clear();pages.clear();restore=null;notified=new Set();
      const old=loading;loading=null;old?.then(doc=>doc.destroy()).catch(()=>{});
    }
    function book(m) {
      if (!loading) { const request=pdfjs().then(pdf=>pdf.getDocument({url:`/api/documents/${encodeURIComponent(m.live.docId)}/${m.live.variant==='retypeset'?'retypeset/':''}file`,disableAutoFetch:true,disableStream:true,isEvalSupported:false}).promise).catch(e=>{if(loading===request)loading=null;throw e;});loading=request;}
      return loading;
    }
    async function pageData(m,n) {
      if(!pages.has(n)){const request=Promise.all([book(m).then(doc=>doc.getPage(n)),source(m,n).catch(()=>null)]).then(async([page,src])=>({page,src,content:await textContent(page)})).catch(e=>{if(pages.get(n)===request)pages.delete(n);throw e;});pages.set(n,request);}
      return pages.get(n);
    }
    async function mount(box,m,n) {
      if(entries.has(box))return;
      const ticket=version,layer=document.createElement('div');layer.className='translation-text-layer';layer.dataset.page=n;layer.dataset.loading='true';box.append(layer);
      const e={box,layer};entries.set(box,e);
      try {
        const {page,src,content}=await pageData(m,n);
        if(version!==ticket||!box.isConnected||entries.get(box)!==e)return;
        const pdf=await pdfjs(),base=page.getViewport({scale:1});
        const viewport=()=>page.getViewport({scale:box.clientWidth/base.width});
        if(content.items.some(i=>i.str?.trim())) {
          layer.classList.add('textLayer');
          const size=()=>{layer.style.setProperty('--total-scale-factor',box.clientWidth/base.width);};size();
          // Keep PDF content-stream order. Translation paragraph order can separate
          // neighbouring formula glyphs and make native selection jump across paragraphs.
          e.renderer=new pdf.TextLayer({textContentSource:content,container:layer,viewport:viewport()});
          await e.renderer.render();
          if(version!==ticket||!box.isConnected||entries.get(box)!==e){e.renderer.cancel();return;}
          e.resize=()=>{size();e.renderer.update({viewport:viewport()});};
        } else if(src?.lines?.length) {
          layer.classList.add('ocr-text-layer');
          for(const line of src.lines){const span=document.createElement('span');span.textContent=line.text;layer.append(span,document.createTextNode('\n'));span._rect=line.rect;}
          e.resize=()=>{for(const span of layer.children){const r=span._rect;Object.assign(span.style,{left:r.x*100+'%',top:r.y*100+'%',fontSize:r.h*box.clientHeight*.83+'px',height:r.h*box.clientHeight+'px',width:'max-content',transform:'none'});const natural=span.offsetWidth;if(natural)span.style.transform=`scaleX(${r.w*box.clientWidth/natural})`;}};e.resize();
          if(!notified.has(n)){notified.add(n);toast('这页使用已有 OCR 文字，选字位置可能有误差，请对照原图。');}
        } else {
          layer.dataset.empty='true';layer.title='这页没有可定位的文字，请切回框选。';
          if(n===currentPage()&&!notified.has(n)){notified.add(n);toast('这页没有可定位的文字，请切回框选，或先识别扫描资料。');}
        }
        delete layer.dataset.loading;layer.hidden=!enabled();
        if(e.resize){e.observer=new ResizeObserver(()=>{if(box.isConnected)e.resize();});e.observer.observe(box);}
        if(drag&&layer.closest('#src,#outer')===drag.root)Object.assign(drag,glyphs(drag.root));
        attemptRestore();
      } catch(error) {
        console.warn('PDF text selection:',error.stack || error);
        if(version!==ticket||!box.isConnected)return;
        layer.remove();entries.delete(box);
        if(n===currentPage()&&!notified.has(n)){notified.add(n);toast('文字层加载未完成，切回框选再点“选字”可重试。');}
      }
    }
    function sync() {
      const m=material(),next=m.live?m.live.docId+':'+(m.live.variant||'original'):'';
      if(next!==bookKey){reset();bookKey=next;clear();}
      for(const [box,e] of entries){if(!box.isConnected){e.observer?.disconnect();e.renderer?.cancel();entries.delete(box);}else e.layer.hidden=!enabled();}
      if(!enabled()||!m.live)return;
      const wanted=new Set([currentPage()-1,currentPage(),currentPage()+1,...(restore?[restore.anchor.page,restore.focus.page]:[])]);
      for(const container of document.querySelectorAll('#src,#outer')) {
        for(const n of wanted){const box=container.querySelector(`.dpage[data-page="${n}"] .pgc,.dpage[data-page="${n}"] .pg`);if(box)mount(box,m,n);}
      }
    }
    function point(node,offset) {
      const layer=layerOf(node);if(!layer)return null;
      const r=document.createRange();r.selectNodeContents(layer);r.setEnd(node,offset);
      const walk=document.createTreeWalker(layer,NodeFilter.SHOW_TEXT);let index=0,t;while((t=walk.nextNode())&&t!==node)index++;
      return {root:layer.closest('#src,#outer').id,page:+layer.dataset.page,offset:r.toString().length,...(t===node?{index,inner:offset}:{})};
    }
    function snapshot() {
      endDrag();dragging=false;
      const s=window.getSelection();if(!s||s.isCollapsed)return;
      const anchor=point(s.anchorNode,s.anchorOffset),focus=point(s.focusNode,s.focusOffset);
      if(anchor&&focus)restore={anchor,focus};
    }
    function at(p) {
      const layer=document.querySelector(`#${p.root} .translation-text-layer[data-page="${p.page}"]:not([data-loading])`);if(!layer)return;
      const exact=document.createTreeWalker(layer,NodeFilter.SHOW_TEXT);if(p.index!==undefined){let node;for(let i=0;i<=p.index;i++)node=exact.nextNode();if(node)return [node,Math.min(p.inner,node.length)];}
      const walk=document.createTreeWalker(layer,NodeFilter.SHOW_TEXT);let left=p.offset,node,last;
      while(node=walk.nextNode()){last=node;if(left<=node.length)return [node,left];left-=node.length;}
      return last&&[last,last.length];
    }
    function attemptRestore() {
      if(!restore)return;const a=at(restore.anchor),f=at(restore.focus);if(!a||!f)return;
      restore=null;window.getSelection().setBaseAndExtent(...a,...f);schedule();
    }
    function selectionParts() {
      const s=window.getSelection();if(!s?.rangeCount||s.isCollapsed)return [];
      const first=layerOf(s.anchorNode),last=layerOf(s.focusNode);
      if(!first||!last||first.closest('#src,#outer')!==last.closest('#src,#outer'))return [];
      const range=s.getRangeAt(0),root=first.closest('#src,#outer'),parts=[];
      for(const layer of root.querySelectorAll('.translation-text-layer:not([hidden]):not([data-loading])')) {
        if(!range.intersectsNode(layer))continue;
        const r=range.cloneRange();if(!layer.contains(r.startContainer))r.setStart(layer,0);if(!layer.contains(r.endContainer))r.setEnd(layer,layer.childNodes.length);
        const fragment=r.cloneContents();fragment.querySelectorAll('br').forEach(br=>br.replaceWith(document.createTextNode('\n')));
        const text=fragment.textContent.trim();if(!norm(text))continue;
        const box=layer.parentElement,b=box.getBoundingClientRect(),rects=[];
        for(const raw of r.getClientRects()) {
          const x=Math.max(0,(raw.left-b.left)/b.width),y=Math.max(0,(raw.top-b.top)/b.height),right=Math.min(1,(raw.right-b.left)/b.width),bottom=Math.min(1,(raw.bottom-b.top)/b.height);
          if(right-x<.001||bottom-y<.001)continue;
          const rect={x,y,w:right-x,h:bottom-y};
          if(!rects.some(old=>Math.abs(old.x-x)<.001&&Math.abs(old.y-y)<.001&&Math.abs(old.w-rect.w)<.001&&Math.abs(old.h-rect.h)<.001))rects.push(rect);
        }
        if(rects.length)parts.push({box,n:+layer.dataset.page,text,rects,rect:union(rects)});
      }
      return parts;
    }
    // Absolute PDF runs are not normal flowing text. Native hit testing in the gaps
    // can choose a distant run; resolve the pointer against actual glyph rectangles.
    function glyphs(root) {
      const result=[],scroller=root.querySelector('.scroller'),view=scroller?.getBoundingClientRect();
      const scale=view?.height/scroller?.offsetHeight||1,top=(scroller?.scrollTop||0)*scale;
      const segmenter=typeof Intl.Segmenter==='function'?new Intl.Segmenter(undefined,{granularity:'grapheme'}):null;
      const layers=[...root.querySelectorAll('.translation-text-layer:not([hidden]):not([data-loading])')].filter(layer=>{const b=layer.getBoundingClientRect();return !view||(b.bottom>=view.top-view.height&&b.top<=view.bottom+view.height);});
      for(const span of layers.flatMap(layer=>[...layer.querySelectorAll('span')])){
        const node=span.firstChild;if(node?.nodeType!==3||!node.length)continue;
        let offset=0;
        const chunks=segmenter?[...segmenter.segment(node.data)].map(x=>x.segment):Array.from(node.data);
        const r=document.createRange();
        for(const char of chunks){const start=offset;offset+=char.length;r.setStart(node,start);r.setEnd(node,offset);const b=r.getBoundingClientRect();if(b.width>.1&&b.height>.1)result.push({node,start,end:offset,x:b.x,y:b.y+top,w:b.width,h:b.height,rtl:span.dir==='rtl'});}
      }
      return {items:result,scroller,scale,root};
    }
    function hit(data,x,y){
      y+=(data.scroller?.scrollTop||0)*data.scale;let best,score=Infinity;
      for(const g of data.items){const dx=Math.max(g.x-x,0,x-g.x-g.w),dy=Math.max(g.y-y,0,y-g.y-g.h),d=dx*dx+9*dy*dy+.0001*((x-g.x-g.w/2)**2+(y-g.y-g.h/2)**2);if(d<score){score=d;best=g;}}
      if(!best)return null;const after=(x>best.x+best.w/2)!==best.rtl;return [best.node,after?best.end:best.start];
    }
    function moveSelection(){
      if(!drag)return;const focus=hit(drag,drag.x,drag.y);if(focus&&drag.anchor[0].isConnected)window.getSelection().setBaseAndExtent(...drag.anchor,...focus);
    }
    function dragScroll(){
      scrollFrame=0;if(!drag)return;const sc=drag.scroller,b=sc?.getBoundingClientRect();
      if(b){const delta=drag.y<b.top+18?-Math.min(14,(b.top+18-drag.y)/2):drag.y>b.bottom-18?Math.min(14,(drag.y-b.bottom+18)/2):0;
        if(delta){const old=sc.scrollTop;sc.scrollTop+=delta;if(sc.scrollTop!==old){moveSelection();scrollFrame=requestAnimationFrame(dragScroll);}}}
    }
    function endDrag(){drag=null;cancelAnimationFrame(scrollFrame);scrollFrame=0;}
    document.addEventListener('mousedown',e=>{
      if(!enabled()||e.button||e.detail>1||!layerOf(e.target))return;
      const data=glyphs(layerOf(e.target).closest('#src,#outer')),point=hit(data,e.clientX,e.clientY);if(!point)return;
      e.preventDefault();const selected=window.getSelection();
      const anchor=e.shiftKey&&layerOf(selected.anchorNode)?[selected.anchorNode,selected.anchorOffset]:point;
      drag={...data,anchor,x:e.clientX,y:e.clientY};dragging=true;moveSelection();
    });
    document.addEventListener('pointermove',e=>{if(!drag||!(e.buttons&1))return;drag.x=e.clientX;drag.y=e.clientY;moveSelection();if(!scrollFrame)scrollFrame=requestAnimationFrame(dragScroll);});
    function finish() {
      if(!enabled()||dragging||restore)return;
      const parts=selectionParts();if(!parts.length){clear();return;}
      const first=parts[0];select(first,first.rect,parts.map(p=>p.text).join('\n'),parts);
    }
    function schedule(){clearTimeout(timer);timer=setTimeout(finish,120);}
    document.addEventListener('selectionchange',()=>{if(enabled()&&!dragging)schedule();});
    document.addEventListener('pointerdown',e=>{if(e.target.closest('.mpop'))return;restore=null;dragging=!!layerOf(e.target);if(dragging)clear();});
    document.addEventListener('pointerup',e=>{if(e.target.closest('.mpop'))return;endDrag();dragging=false;schedule();});
    document.addEventListener('pointercancel',()=>{endDrag();dragging=false;schedule();});
    document.addEventListener('keyup',e=>{if(e.key==='Shift'||e.key.startsWith('Arrow'))schedule();});
    document.addEventListener('dragstart',e=>{if(layerOf(e.target))e.preventDefault();});
    function toggle(){endDrag();dragging=false;restore=null;notified.clear();clearTimeout(timer);window.getSelection()?.removeAllRanges();clear();sync();}
    return {sync,toggle,snapshot};
  }
  return {create};
})();
