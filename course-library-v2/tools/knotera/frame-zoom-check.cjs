const {webkit,chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright'),fs=require('node:fs'),assert=require('node:assert/strict');
const base=process.env.KNOTERA_BASE||'http://127.0.0.1:8871';
(async()=>{const b=await(process.env.WEBKIT?webkit.launch():chromium.launch({executablePath:process.env.CHROMIUM_PATH}));try{
 const p=await b.newPage({viewport:{width:1500,height:1000},reducedMotion:'reduce'}),errors=[];p.on('pageerror',e=>errors.push(e.message));
 if(process.env.KNOTERA_HTML)await p.route('**/knotera.html*',r=>r.fulfill({body:fs.readFileSync(process.env.KNOTERA_HTML),contentType:'text/html'}));
 const boot=await(await p.request.get(base+'/api/studia/bootstrap')).json(),m=boot.materials.find(m=>m.category==='board')||boot.materials[0];
 await p.route('**/api/**',r=>['GET','HEAD'].includes(r.request().method())?r.continue():r.abort());
 await p.goto(base+'/course-library-v2/knotera.html#m'+m.material_id.slice(0,10),{waitUntil:'networkidle'});
 const sourceBefore=await p.locator('#scroller .pgc').first().evaluate(el=>el.clientWidth);
 await p.locator('#foldBtn').click();await p.waitForFunction(()=>document.querySelector('#frameBtn').getBoundingClientRect().height>0);await p.waitForTimeout(600);await p.locator('#frameBtn').click();
 await p.waitForFunction(()=>document.body.classList.contains('viewing'));
 const sc=p.locator('.fwin'),menu=p.locator('#vhead [data-source-menu]'),plus=p.locator('#vhead [data-source-zoom="in"]'),scale=p.locator('#vhead [data-source-scale]');
 const open=async()=>{if(await menu.getAttribute('aria-expanded')==='false')await menu.click();};
 const state=()=>sc.evaluate(el=>{const view=el.getBoundingClientRect(),pages=[...el.querySelectorAll('.crop')],y=el.scrollTop+el.clientHeight/2,anchor=pages.find(p=>y<p.offsetTop+p.offsetHeight+18)||pages.at(-1);return {w:pages[0].offsetWidth,h:pages[0].offsetHeight,page:+anchor.dataset.page,fy:(y-anchor.offsetTop)/anchor.offsetHeight,fx:(el.scrollLeft+el.clientWidth/2-pages[0].offsetLeft)/pages[0].offsetWidth,left:el.scrollLeft,top:el.scrollTop,range:el.scrollWidth-el.clientWidth,view:{x:view.x,y:view.y,w:view.width,h:view.height}};});
 const before=await state(),bar=await p.locator('#vhead').boundingBox();assert.ok(before.view.y+before.view.h<=bar.y+1);assert.equal(await menu.getAttribute('aria-expanded'),'false');
 await open();for(let i=0;i<4;i++)await plus.click();await p.waitForTimeout(120);const zoomed=await state();assert.equal(await scale.textContent(),'200%');assert.ok(Math.abs(zoomed.w/before.w-2)<.01);assert.ok(zoomed.range>200);assert.equal(zoomed.page,before.page);assert.ok(Math.abs(zoomed.fy-before.fy)<.015);assert.ok(Math.abs(zoomed.fx-before.fx)<.015);
 // Content drags pan within the focused viewport; they must not unfold the book.
 const r=zoomed.view;await p.mouse.move(r.x+r.w*.6,r.y+r.h*.5);await p.mouse.down();await p.mouse.move(r.x+r.w*.6-110,r.y+r.h*.5-65,{steps:6});await p.mouse.up();await p.waitForTimeout(100);const moved=await state();assert.ok(moved.left>zoomed.left+90);assert.ok(moved.top>zoomed.top+50);assert.ok(await p.locator('body').evaluate(el=>el.classList.contains('viewing')));
 const cancelled=await sc.evaluate(el=>{const r=el.getBoundingClientRect(),e=new WheelEvent('wheel',{bubbles:true,cancelable:true,ctrlKey:true,deltaY:-12,clientX:r.x+250,clientY:r.y+250});el.dispatchEvent(e);return e.defaultPrevented;});assert.ok(cancelled);assert.notEqual(await scale.textContent(),'200%');
 await open();await p.locator('#vhead [data-source-zoom="fit"]').click();assert.equal(await scale.textContent(),'100%');assert.ok(Math.abs((await state()).w-before.w)<2);
 await plus.click();await p.keyboard.press('Escape');await p.screenshot({path:'/tmp/knotera-frame-zoom.png'});
 const page=await p.locator('#scrub').getAttribute('aria-valuenow');await p.locator('#vhead [data-frame-close]').click();await p.waitForFunction(()=>!document.body.classList.contains('viewing')&&document.querySelector('#focus').hidden);
 assert.equal(await p.locator('#scrub').getAttribute('aria-valuenow'),page);assert.equal(await p.locator('#scroller .pgc').first().evaluate(el=>el.clientWidth),sourceBefore);
 await p.locator('#frameBtn').click();await p.waitForFunction(()=>document.body.classList.contains('viewing'));assert.equal(await scale.textContent(),'125%');
 await p.setViewportSize({width:1300,height:900});await p.waitForTimeout(500);await p.waitForFunction(()=>document.body.classList.contains('viewing'));assert.equal(await scale.textContent(),'125%');
 assert.deepEqual(errors,[]);console.log('Frame zoom passed: reserved footer, zoom anchor, pan without unfolding, pinch, fit, source unchanged, reopen and resize');
}finally{await b.close();}})().catch(e=>{console.error(e);process.exit(1)});
