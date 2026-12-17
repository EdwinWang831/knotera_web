// Actual dragging over split PDF runs. Translation block order must never determine selection order.
const {webkit,chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const base=process.env.KNOTERA_BASE||'http://127.0.0.1:8863';
if(!/^http:\/\/(127\.0\.0\.1|localhost):/.test(base))throw Error('Local fixture required');
(async()=>{
 const browser=await(process.env.WEBKIT?webkit.launch():chromium.launch({executablePath:process.env.CHROMIUM_PATH}));
 try{
  const p=await browser.newPage({viewport:{width:1380,height:900},reducedMotion:'reduce'}),errors=[];p.on('pageerror',e=>errors.push(e.message));
  const boot=await(await p.request.get(base+'/api/studia/bootstrap')).json();
  const file=fs.readFileSync(path.join(process.env.FIXTURE_DIR,'selection-runs.pdf'));
  const uploaded=await p.request.post(base+`/api/library/subjects/${boot.subjects[0].id}/documents`,{multipart:{file:{name:'Selection runs.pdf',mimeType:'application/pdf',buffer:file},category:'textbook'}});assert.ok(uploaded.ok());
  const next=await(await p.request.get(base+'/api/studia/bootstrap')).json(),m=next.materials.find(x=>x.title==='Selection runs');assert.ok(m);
  // Paragraph extraction can miss a fragment of an equation. Keep text geometry independent.
  await p.route('**/translation-source?*',async route=>{const response=await route.fetch(),src=await response.json();src.blocks=src.lines.filter(l=>l.text.startsWith('Row ')).map((l,i)=>({id:'b'+i,text:l.text,rect:{...l.rect,w:Math.min(l.rect.w,.14)}}));await route.fulfill({response,json:src});});
  if(process.env.SELECTION_SCRIPT)await p.route('**/assets/knotera/selection.js*',r=>r.fulfill({body:fs.readFileSync(process.env.SELECTION_SCRIPT),contentType:'text/javascript'}));
  await p.goto(base+'/course-library-v2/knotera.html#m'+m.material_id.slice(0,10),{waitUntil:'networkidle'});
  await p.locator('#srchead [data-select-mode]').click();await p.locator('#src .textLayer:not([data-loading])').first().waitFor();
  const spans=p.locator('#src .dpage[data-page="1"] .textLayer span');
  const first=spans.filter({hasText:/^Row 1:/}).first(),last=spans.filter({hasText:/then continue/}).first();
  await first.scrollIntoViewIfNeeded();
  const point=(loc,end)=>loc.evaluate((el,end)=>{const t=el.firstChild,r=document.createRange(),n=end?t.length-2:1;r.setStart(t,n);r.setEnd(t,n+1);const b=r.getBoundingClientRect();return {x:b.x+Math.max(1,Math.min(2,b.width*.3)),y:b.y+b.height*.5};},end);
  async function drag(reverse=false){
   const a=await point(reverse?last:first,reverse),z=await point(reverse?first:last,!reverse);let maxHeight=0;
   await p.mouse.move(a.x,a.y);await p.mouse.down();
   for(let i=1;i<=24;i++){
    await p.mouse.move(a.x+(z.x-a.x)*i/24,a.y+(z.y-a.y)*i/24);
    const data=await p.evaluate(()=>{const s=getSelection();if(s.isCollapsed)return {text:'',height:0};const rs=[...s.getRangeAt(0).getClientRects()].filter(r=>r.width>.5&&r.height>.5);return {text:s.toString(),height:Math.max(...rs.map(r=>r.bottom))-Math.min(...rs.map(r=>r.top))};});
    assert.doesNotMatch(data.text,/Row [234]:/,'A horizontal drag must stay on its physical line');maxHeight=Math.max(maxHeight,data.height);
   }
   await p.mouse.up();assert.ok(maxHeight<40,`Selection jumped to ${maxHeight}px`);
   await p.locator('[data-mark-cancel]').click();
  }
  await drag();await drag(true);
  await p.setViewportSize({width:1080,height:850});await p.waitForTimeout(700);await first.scrollIntoViewIfNeeded();await drag();
  assert.deepEqual(errors,[]);console.log('Split PDF runs: every drag step stays on the same line, forward/backward and after resize');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
