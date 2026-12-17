// Isolated app regression only. Pointer-pressure events are simulated, not iPad hardware proof.
const {chromium,webkit}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const base=process.env.KNOTERA_BASE||'http://127.0.0.1:18798';
if(!/^http:\/\/(127\.0\.0\.1|localhost):/.test(base))throw Error('local disposable fixture required');
const out=process.env.ARTIFACT_DIR||'/tmp/knotera-ink-check';fs.mkdirSync(out,{recursive:true});
(async()=>{
 for(const[name,engine]of[['chromium',chromium],['webkit',webkit]]){
  if(process.env.INK_ENGINE&&process.env.INK_ENGINE!==name)continue;
  const b=await engine.launch();try{
   const ctx=await b.newContext({viewport:{width:1440,height:960},hasTouch:true});
   await ctx.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//,r=>r.abort());
   const p=await ctx.newPage(),errors=[];let phase='reader';
   // Retry only reset transport connections (the SSH fixture can outlive HTTP keep-alive).
   const get=url=>p.request.get(url,{maxRetries:2});p.on('pageerror',e=>{errors.push({phase,message:e.message,stack:e.stack});if(process.env.INK_DEBUG)console.error('pageerror',phase,p.url(),e.stack);});p.on('dialog',d=>d.accept());
   const initialLibrary=await (await get(base+'/api/library')).json();
   const textbook=initialLibrary.subjects.flatMap(s=>s.materials).find(m=>m.category==='textbook');assert.ok(textbook);
   await p.goto(base+'/course-library-v2/knotera.html#m'+textbook.id.slice(0,10),{waitUntil:'domcontentloaded'});
   const box=p.locator('#src .dpage[data-page="1"] .pgc, #src .dpage[data-page="1"] .pg');
   await box.locator('.ink-layer').waitFor();
   const doc=(await box.locator('img').getAttribute('src')).match(/documents\/([^/]+)\//)[1];
   const endpoint=base+`/api/documents/${doc}/ink/1`;
   const read=async()=> (await get(endpoint)).json();
   const settled=()=>p.waitForFunction(()=>[...document.querySelectorAll('.ink-status')].some(e=>e.textContent.startsWith('笔迹已保存')));
   const before=await read();if(before.strokes.length)await p.request.post(endpoint,{data:{operation_id:require('node:crypto').randomUUID(),remove:before.strokes.map(s=>s.id)}});
   await p.reload({waitUntil:'domcontentloaded'});await box.locator('.ink-layer').waitFor();await p.locator('#scroller').evaluate(el=>el.scrollTop=0);await p.waitForTimeout(900);
   await p.locator('#src [data-ink-toggle]').click();
   const draw=async(wait=true)=>{const r=await box.boundingBox();await p.mouse.move(r.x+r.width*.25,Math.max(100,r.y+100));await p.mouse.down();await p.mouse.move(r.x+r.width*.5,Math.max(160,r.y+160),{steps:25});await p.mouse.up();if(wait)await p.waitForFunction(()=>[...document.querySelectorAll('.ink-status')].some(e=>e.textContent.startsWith('笔迹已保存')));};
   await draw();let data=await read();assert.equal(data.strokes.length,1);
   const id=data.strokes[0].id,points=data.strokes[0].points;
   assert.equal(data.strokes[0].renderer,'hobby-v1');
   assert.ok(points.length>10);assert.ok(points.every(p=>p.x>=0&&p.x<=1&&p.y>=0&&p.y<=1));
   const bounds=()=>box.locator(`[data-stroke="${id}"]`).evaluate(el=>{const b=el.getBBox(),v=el.ownerSVGElement.viewBox.baseVal;return [b.x/v.width,b.y/v.height,b.width/v.width,b.height/v.height]});
   const anchor=await bounds();
   await p.locator('#divider').focus();await p.keyboard.press('End');await p.waitForTimeout(250);
   (await bounds()).forEach((v,i)=>assert.ok(Math.abs(v-anchor[i])<.002));
   await p.locator('#src [data-source-menu]').click();await p.locator('#src [data-source-zoom="in"]').click();await p.waitForTimeout(250);
   (await bounds()).forEach((v,i)=>assert.ok(Math.abs(v-anchor[i])<.002));
   await p.locator('#src [data-ink-undo]').click();await settled();assert.equal((await read()).strokes.length,0);
   await p.locator('#src [data-ink-redo]').click();await settled();assert.equal((await read()).strokes[0].id,id);
   await p.locator('#scroller').evaluate(el=>{el.scrollTop=0;el.scrollLeft=0});await p.waitForTimeout(350);
   await p.locator('#src [data-ink-tool="eraser"]').click();const r=await box.boundingBox(),mid=points[Math.floor(points.length/2)];
   await p.mouse.move(r.x+mid.x*r.width,r.y+mid.y*r.height);await p.mouse.down();await p.mouse.up();await settled();assert.equal((await read()).strokes.length,0);
   await p.locator('#src [data-ink-undo]').click();await settled();assert.equal((await read()).strokes[0].id,id);
   await p.locator('#foldBtn').click();await p.waitForFunction(()=>document.body.classList.contains('folded'));await p.waitForTimeout(800);
   assert.ok(await p.locator(`#outer [data-stroke="${id}"]`).count());
   await p.locator('#foldBtn').click();await p.waitForFunction(()=>document.getElementById('leafR').style.transform==='rotateY(0deg)');await p.waitForTimeout(700);
   await p.locator('#src [data-ink-tool="pen"]').click();
   // A failed POST keeps the pending operation and a scoped durable draft; retry after reload.
   phase='offline';
   await p.route('**/ink/**',async route=>route.request().method()==='POST'?route.fulfill({status:503,contentType:'application/json',body:'{"detail":"模拟断网"}'}):route.continue());
   await draw(false);await p.waitForFunction(()=>[...document.querySelectorAll('.ink-status')].some(e=>e.textContent.includes('模拟断网')));
   assert.ok((await p.locator('#src .ink-status').innerText()).includes('尚未保存')||(await p.locator('#src .ink-status').innerText()).includes('重试'));
   assert.ok(await p.evaluate(()=>Object.keys(localStorage).some(k=>k.includes('ink.pending'))));
   await p.unroute('**/ink/**');await p.reload({waitUntil:'domcontentloaded'});await box.locator('.ink-layer').waitFor();
   await p.waitForFunction(()=>[...document.querySelectorAll('.ink-status')].some(e=>e.textContent.startsWith('笔迹已保存')));
   assert.equal((await read()).strokes.length,2);
   phase='reader';
   await p.locator('#src [data-ink-toggle]').click();
   // Synthetic pen events supply distinct pressure samples. Real mouse gestures above test pointer capture.
   await box.evaluate(el=>{
    const r=el.getBoundingClientRect(),capture=el.setPointerCapture;el.setPointerCapture=()=>{};
    for(const[type,x,y,pressure]of[['pointerdown',.3,100,.1],['pointermove',.36,125,.9],['pointerup',.4,135,0]])el.dispatchEvent(new PointerEvent(type,{bubbles:true,pointerId:432,pointerType:'pen',button:0,buttons:type==='pointerup'?0:1,isPrimary:true,clientX:r.x+r.width*x,clientY:Math.max(80,r.y+y),pressure}));
    el.setPointerCapture=capture;
   });await settled();data=await read();const last=data.strokes.at(-1);assert.equal(data.strokes.length,3);assert.ok(last.points.some(v=>Math.abs(v.pressure-.1)<.001)&&last.points.some(v=>Math.abs(v.pressure-.9)<.001),JSON.stringify(last.points));
   // Touch scroll is separate from handwriting; a palm during a pen stroke makes no mark or jump.
   await p.waitForTimeout(700);const top=await p.locator('#scroller').evaluate(el=>el.scrollTop);
   await box.evaluate(el=>{const r=el.getBoundingClientRect(),capture=el.setPointerCapture;el.setPointerCapture=()=>{};for(const[type,y]of[['pointerdown',250],['pointermove',150],['pointerup',150]])el.dispatchEvent(new PointerEvent(type,{bubbles:true,pointerType:'touch',pointerId:433,isPrimary:true,clientX:r.x+r.width*.5,clientY:y,button:0}));el.setPointerCapture=capture;});
   assert.ok((await p.locator('#scroller').evaluate(el=>el.scrollTop))>top+80);
   await p.locator('#scroller').evaluate(el=>el.scrollTop=0);await p.waitForTimeout(400);
   const savedCount=(await read()).strokes.length;
   await box.evaluate(el=>{
    const r=el.getBoundingClientRect(),capture=el.setPointerCapture;el.setPointerCapture=()=>{};
    const fire=(target,type,id,pointerType,x,y)=>target.dispatchEvent(new PointerEvent(type,{bubbles:true,pointerId:id,pointerType,isPrimary:true,button:0,buttons:1,clientX:x,clientY:y,pressure:.5}));
    fire(el,'pointerdown',444,'pen',r.x+r.width*.4,120);
    fire(el,'pointermove',444,'pen',r.x+r.width*.45,140);
    fire(el,'pointerdown',445,'touch',r.x+r.width*.6,250);
    fire(el,'pointermove',445,'touch',r.x+r.width*.6,100);
    fire(el,'pointerup',445,'touch',r.x+r.width*.6,100);
    fire(el,'pointercancel',444,'pen',r.x+r.width*.45,140);el.setPointerCapture=capture;
   });assert.equal(await p.locator('#scroller').evaluate(el=>el.scrollTop),0);
   assert.equal((await read()).strokes.length,savedCount);assert.equal(await p.locator('.ink-preview').count(),0);
   // A rejected stroke must not block later undo/erase forever.
   await p.route('**/ink/**',route=>route.request().method()==='POST'?route.fulfill({status:413,contentType:'application/json',body:'{"detail":"模拟笔迹额度已满"}'}):route.continue());
   await draw(false);await p.waitForFunction(()=>[...document.querySelectorAll('.ink-status')].some(e=>e.textContent.includes('模拟笔迹额度已满')));
   await p.unroute('**/ink/**');await p.locator('#src [data-ink-undo]').click();
   await p.waitForFunction(()=>[...document.querySelectorAll('.ink-status')].some(e=>e.textContent.startsWith('笔迹已保存')));
   assert.equal((await read()).strokes.length,savedCount);
   await p.screenshot({path:path.join(out,name+'-ink.png')});
   await p.setViewportSize({width:390,height:844});await p.waitForTimeout(600);
   // The front of the phone is the answers panel; fold to show the source.
   await p.locator('#foldBtn').click();await p.waitForFunction(()=>document.getElementById('leafR').style.transform==='rotateY(-180deg)');await p.waitForTimeout(500);
   await p.screenshot({path:path.join(out,name+'-ink-phone.png')});const tools=p.locator('.ink-tools:visible');assert.equal(await tools.count(),1);
   const tr=await tools.boundingBox();assert.ok(tr.x>=-1&&tr.x+tr.width<=391&&tr.y>=0);
   await p.screenshot({path:path.join(out,name+'-ink-phone.png')});
   // Live slide decks use the same continuous reader, including the tablet layout.
   const library=await (await get(base+'/api/library')).json();
   const slide=library.subjects.flatMap(s=>s.materials).find(m=>m.category==='slides');assert.ok(slide);
   await p.setViewportSize({width:1024,height:768});
   await p.goto(base+'/course-library-v2/knotera.html?ink-check=slides#m'+slide.id.slice(0,10),{waitUntil:'domcontentloaded'});
   const slideBox=p.locator('#src .dpage[data-page="1"] .pgc');await slideBox.locator('.ink-layer').waitFor();await p.locator('#scroller').evaluate(el=>el.scrollTop=0);await p.waitForTimeout(700);
   await p.locator('#src [data-ink-toggle]').click();const sb=await slideBox.boundingBox();
   const slideEndpoint=base+`/api/documents/${slide.document_id}/ink/1`,slideBefore=await (await get(slideEndpoint)).json();
   await p.mouse.move(sb.x+sb.width*.25,Math.max(100,sb.y+100));await p.mouse.down();await p.mouse.move(sb.x+sb.width*.6,Math.max(150,sb.y+150),{steps:20});await p.mouse.up();
   await p.waitForFunction(()=>[...document.querySelectorAll('.ink-status')].some(e=>e.textContent.startsWith('笔迹已保存')));
   assert.equal((await (await get(slideEndpoint)).json()).strokes.length,slideBefore.strokes.length+1);
   await p.locator('#scroller').evaluate(el=>el.scrollTop=60);await p.waitForTimeout(500);
   assert.ok(!(await p.locator('#src .source-page-mobile').textContent()).startsWith('1 /'));
   await p.locator('#src [data-ink-undo]').click();
   await p.waitForFunction(()=>[...document.querySelectorAll('.ink-status')].some(e=>e.textContent.startsWith('笔迹已保存')));
   assert.equal((await (await get(slideEndpoint)).json()).strokes.length,slideBefore.strokes.length);
   await p.locator('#src [data-ink-redo]').click();
   await p.waitForFunction(()=>[...document.querySelectorAll('.ink-status')].some(e=>e.textContent.startsWith('笔迹已保存')));
   assert.equal((await (await get(slideEndpoint)).json()).strokes.length,slideBefore.strokes.length+1);
   await p.screenshot({path:path.join(out,name+'-ink-tablet-slides.png')});
   // Sparse curved pen samples (including a pressure-only duplicate) exercise
   // Hobby fitting, exact preview/replay and erasing away from the raw chords.
   phase='hobby';
   const result=await slideBox.evaluate(el=>{
    const r=el.getBoundingClientRect(),capture=el.setPointerCapture;el.setPointerCapture=()=>{};
    const fire=(type,x,y,pressure)=>el.dispatchEvent(new PointerEvent(type,{bubbles:true,pointerId:900,pointerType:'pen',button:0,buttons:type==='pointerup'?0:1,isPrimary:true,clientX:r.x+x*r.width,clientY:r.y+y*r.height,pressure}));
    fire('pointerdown',.15,.6,.2);fire('pointermove',.15,.6,.8);
    fire('pointermove',.5,.15,.9);fire('pointermove',.85,.6,.3);
    const preview=el.querySelector('.ink-preview').getAttribute('d');
    fire('pointerup',.85,.6,0);el.setPointerCapture=capture;return {preview};
   });await settled();
   let curves=await (await get(slideEndpoint)).json(),curve=curves.strokes.at(-1);
   assert.equal(curve.renderer,'hobby-v1');assert.equal(curve.points.length,4);
   const curvePath=()=>slideBox.locator(`[data-stroke="${curve.id}"]`).getAttribute('d');
   assert.equal(await curvePath(),result.preview);assert.ok(!/NaN|Infinity/.test(result.preview));
   await p.reload({waitUntil:'domcontentloaded'});await slideBox.locator(`[data-stroke="${curve.id}"]`).waitFor();
   assert.equal(await curvePath(),result.preview);
   await p.locator('#src [data-ink-toggle]').click();await p.locator('#src [data-ink-tool="eraser"]').click();
   const offset=await slideBox.evaluate(async(el,stroke)=>{
    const {strokeGeometry}=await import('/course-library-v2/assets/knotera/ink-geometry.mjs');
    const r=el.getBoundingClientRect(),h=1000*el.clientHeight/el.clientWidth,g=strokeGeometry(stroke,h);
    const raw=stroke.points.map(p=>({x:p.x*r.width,y:p.y*r.height}));
    const dist=(p,a,b)=>{const dx=b.x-a.x,dy=b.y-a.y,t=Math.max(0,Math.min(1,((p.x-a.x)*dx+(p.y-a.y)*dy)/(dx*dx+dy*dy||1)));return Math.hypot(p.x-a.x-t*dx,p.y-a.y-t*dy);};
    const samples=g.center.map(p=>({x:p.x/1000*r.width,y:p.y/h*r.height}));
    const ranked=samples.map(p=>({...p,d:Math.min(...raw.slice(1).map((q,i)=>dist(p,raw[i],q)))})).sort((a,b)=>b.d-a.d),at=ranked[0];
    const capture=el.setPointerCapture;el.setPointerCapture=()=>{};
    for(const type of ['pointerdown','pointerup'])el.dispatchEvent(new PointerEvent(type,{bubbles:true,pointerId:901,pointerType:'pen',button:0,buttons:type==='pointerup'?0:1,isPrimary:true,clientX:r.x+at.x,clientY:r.y+at.y,pressure:.5}));
    el.setPointerCapture=capture;return at.d;
   },curve);
   assert.ok(offset>16,'eraser probe must be beyond the old raw-chord hit region');
   await settled();assert.ok(!(await (await get(slideEndpoint)).json()).strokes.some(s=>s.id===curve.id));
   await p.locator('#src [data-ink-undo]').click();await settled();assert.equal(await curvePath(),result.preview);
   await p.locator('#src [data-ink-tool="pen"]').click();
   await slideBox.evaluate(el=>{
    const r=el.getBoundingClientRect(),capture=el.setPointerCapture;el.setPointerCapture=()=>{};
    for(const type of ['pointerdown','pointermove','pointerup'])el.dispatchEvent(new PointerEvent(type,{bubbles:true,pointerId:902,pointerType:'pen',button:0,buttons:type==='pointerup'?0:1,isPrimary:true,clientX:r.x+r.width*.5,clientY:r.y+r.height*.2,pressure:.6}));
    el.setPointerCapture=capture;
   });await settled();
   const dot=(await (await get(slideEndpoint)).json()).strokes.at(-1);
   const dotBounds=await slideBox.locator(`[data-stroke="${dot.id}"]`).evaluate(el=>{const b=el.getBBox();return {w:b.width,h:b.height};});
   assert.ok(dotBounds.w>0&&dotBounds.h>0);
   assert.deepEqual(errors,[]);
   // A failed transitive Hobby import must keep the source reader available.
   const failed=await b.newContext({viewport:{width:1440,height:960}}),fp=await failed.newPage();
   await fp.route('**/hobby.mjs',r=>r.abort());
   await fp.goto(base+'/course-library-v2/knotera.html#m'+textbook.id.slice(0,10),{waitUntil:'domcontentloaded'});
   await fp.locator('#src .dpage img').first().waitFor();
   await fp.locator('#src button[disabled][title="手写功能未加载，请刷新重试"]').waitFor();
   await failed.close();
   console.log(name+': draw/save, reload/offline retry, erase/undo/redo across pages, quota recovery, resize/zoom/fold alignment, simulated pressure/palm/cancel/touch, phone/tablet, Hobby preview/replay, curved eraser, dot and module failure passed');
  }finally{await b.close();}
 }
})().catch(e=>{console.error(e);process.exit(1)});
