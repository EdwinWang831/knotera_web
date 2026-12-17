// Exercise actual browser selection gestures, including a resize while text is selected.
const {webkit,chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict');
const base=process.env.KNOTERA_BASE||'http://127.0.0.1:8843';
if(!/^http:\/\/(127\.0\.0\.1|localhost):/.test(base))throw Error('Local fixture required');
(async()=>{
 const browser=await (process.env.WEBKIT?webkit.launch():chromium.launch({executablePath:process.env.CHROMIUM_PATH}));
 try{
  const p=await browser.newPage({viewport:{width:1380,height:900},reducedMotion:'reduce'}),errors=[];
  p.on('pageerror',e=>errors.push(e.message));
  await p.addInitScript(()=>{Object.defineProperty(navigator,'clipboard',{value:{writeText:async text=>{window.copiedText=text;}}});});
  const boot=await (await p.request.get(base+'/api/studia/bootstrap')).json(),m=boot.materials.find(m=>m.title==='极限讲义');
  const old=await(await p.request.get(base+`/api/documents/${m.document_id}/reader-state`)).json();
  await p.request.patch(base+`/api/documents/${m.document_id}/reader-state`,{data:{ops:[{op:'page',page:1},...(old.annotations||[]).map(a=>({op:'delete',id:a.id}))]}});
  await p.goto(base+'/course-library-v2/knotera.html#m'+m.material_id.slice(0,10),{waitUntil:'networkidle'});
  await p.locator('#srchead [data-select-mode]').click();
  const lines=()=>p.locator('#src .dpage[data-page="1"] .textLayer span');
  await lines().first().waitFor({timeout:20000});
  const line=n=>lines().filter({hasText:new RegExp('^Line '+n+':')}).first();
  async function point(loc,index){return loc.evaluate((el,i)=>{const t=el.firstChild,r=document.createRange();r.setStart(t,i);r.setEnd(t,i+1);const b=r.getBoundingClientRect();return {x:b.left+Math.max(1,Math.min(2,b.width*.3)),y:b.top+b.height*.5};},index);}
  async function drag(start,a,end,b){await start.scrollIntoViewIfNeeded();const x=await point(start,a),y=await point(end,b);await p.mouse.move(x.x,x.y);await p.mouse.down();await p.mouse.move(y.x,y.y,{steps:16});await p.mouse.up();await p.locator('[data-mark-copy]').waitFor();return p.evaluate(()=>getSelection().toString());}
  const selected=await drag(line(1),0,line(3),24);
  assert.match(selected,/Line 1:/);assert.match(selected,/Line 2:/);assert.match(selected,/Line 3:/);
  await p.locator('[data-mark-copy]').click();
  assert.equal(await p.evaluate(()=>window.copiedText),selected.trim());
  await p.locator('[data-mark-as="yellow"]').click();
  await p.waitForFunction(()=>!getSelection().toString());
  const state=await (await p.request.get(base+`/api/documents/${m.document_id}/reader-state`)).json();
  assert.equal(state.annotations.length,1);
  const rects=state.annotations[0].rects||state.annotations[0].regions;
  assert.ok(rects?.length>=3,JSON.stringify(state.annotations[0]));
  assert.ok(rects.every(r=>r.h<.04),'Each line is highlighted separately');
  console.log('Mouse drag and multiline highlight passed');
  const before=await drag(line(4),0,line(4),30);
  await p.setViewportSize({width:1080,height:850});
  await p.waitForTimeout(1000);
  await p.waitForFunction(text=>getSelection().toString()===text,before,{timeout:20000});
  await p.locator('[data-mark-copy]').waitFor();
  const box=await p.locator('.mpop').boundingBox();assert.ok(box.x>=0&&box.x+box.width<=1080);
  const after=await drag(line(5),0,line(5),30);assert.match(after,/Line 5:/);
  console.log('Resize preserves the selected text; subsequent drag stays aligned');
  // Shift+Arrow must extend native selection, rather than turn the page.
  const pageBefore=await p.locator('#srchead .ring').textContent();
  await p.keyboard.press('Shift+ArrowRight');
  assert.equal(await p.locator('#srchead .ring').textContent(),pageBefore);
  await p.locator('[data-mark-cancel]').click();
  await p.locator('#src .dpage[data-page="2"]').scrollIntoViewIfNeeded();
  const next=p.locator('#src .dpage[data-page="2"] .textLayer span').filter({hasText:/^Line 1:/}).first();
  await next.waitFor({timeout:15000});
  assert.match(await drag(next,0,next,25),/Line 1:/);
  console.log('Next page and keyboard selection passed');
  await p.locator('[data-mark-cancel]').click();
  // The folded reader uses the same native text geometry and must not treat selection as an unfold swipe.
  await p.keyboard.press('\\');await p.waitForTimeout(900);
  const outer=p.locator('#outer .dpage[data-page="2"] .textLayer span').filter({hasText:/^Line 1:/}).first();
  await outer.waitFor();
  assert.match(await drag(outer,0,outer,25),/Line 1:/);
  assert.equal(await p.evaluate(()=>getSelection().anchorNode.parentElement.closest('#src,#outer').id),'outer');
  assert.deepEqual(errors,[]);
  console.log('Folded reader selection passed; no browser errors');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
