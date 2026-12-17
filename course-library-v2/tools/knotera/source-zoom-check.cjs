const {webkit,chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs');
const base=process.env.KNOTERA_BASE||'http://127.0.0.1:8871';
(async()=>{const b=await(process.env.WEBKIT?webkit.launch():chromium.launch({executablePath:process.env.CHROMIUM_PATH}));try{
 const p=await b.newPage({viewport:{width:1500,height:1000},reducedMotion:'reduce'}),errors=[];p.on('pageerror',e=>errors.push(e.message));
 if(process.env.KNOTERA_HTML)await p.route('**/knotera.html*',r=>r.fulfill({body:fs.readFileSync(process.env.KNOTERA_HTML),contentType:'text/html'}));
 const boot=await(await p.request.get(base+'/api/studia/bootstrap')).json();const m=boot.materials.find(m=>m.category==='board')||boot.materials[0];assert.ok(m);
 await p.route('**/api/**',r=>['GET','HEAD'].includes(r.request().method())?r.continue():r.abort());
 await p.goto(base+'/course-library-v2/knotera.html#m'+m.material_id.slice(0,10),{waitUntil:'networkidle'});
 const menu=p.locator('#srchead [data-source-menu]'),scale=p.locator('#srchead [data-source-scale]');
 const openMenu=async()=>{if(await menu.getAttribute('aria-expanded')==='false')await menu.click();};
 await menu.waitFor();assert.equal(await menu.getAttribute('aria-expanded'),'false');assert.equal(await p.locator('#src .ring').count(),0);
 const bar=await p.locator('#srchead').boundingBox(),view=await p.locator('#scroller').boundingBox();assert.ok(view.y+view.height<=bar.y+1,'footer must not cover source');
 assert.equal(await p.locator('#srchead .source-tool-buttons button').count(),2);await openMenu();
 const plus=p.locator('#srchead [data-source-zoom="in"]'),fit=p.locator('#srchead [data-source-zoom="fit"]');await plus.waitFor();
 const geometry=()=>p.evaluate(()=>{const sc=document.querySelector('#scroller'),box=sc.querySelector('.pgc'),r=document.querySelector('#comp').getBoundingClientRect();return {w:box.clientWidth,h:box.clientHeight,sw:sc.clientWidth,scroll:sc.scrollLeft,top:sc.scrollTop,range:sc.scrollWidth-sc.clientWidth,right:[r.x,r.y,r.width,r.height,getComputedStyle(document.querySelector('#yhead')).fontSize]};});
 const before=await geometry();
 await plus.click();await plus.click();await p.waitForTimeout(200);const after=await geometry();
 assert.ok(Math.abs(after.w/before.w-1.5)<.01);assert.deepEqual(after.right,before.right);assert.equal(await scale.textContent(),'150%');assert.ok(after.range>100);
 // The same centre point remains at the same image coordinate when the first page is in view.
 assert.ok(Math.abs((after.scroll+after.sw/2)/after.w-.5)<.02);
 const sc=p.locator('#scroller'),r=await sc.boundingBox();await p.locator('#srchead [data-source-pan]').click();
 const start=await geometry();await p.mouse.move(r.x+r.width*.6,r.y+r.height*.4);await p.mouse.down();await p.mouse.move(r.x+r.width*.6-85,r.y+r.height*.4-50,{steps:5});await p.mouse.up();await p.waitForTimeout(100);const moved=await geometry();
 assert.ok(moved.scroll>start.scroll+60);assert.equal(await p.locator('.mbox').count(),0);
 await openMenu();await p.locator('#srchead [data-source-pan]').click();
 // Box selection is expressed in PDF coordinates at the new scale and horizontal offset.
 const box=sc.locator('.pgc').first(),q=await box.boundingBox();const x=r.x+130,y=Math.max(r.y+100,q.y+100);
 await p.mouse.move(x,y);await p.mouse.down();assert.equal(await menu.getAttribute('aria-expanded'),'false');assert.ok(await p.locator('#src').evaluate(el=>el.classList.contains('source-selecting')));await p.mouse.move(x+100,y+70,{steps:5});await p.mouse.up();await p.locator('#src .mpop').waitFor();assert.equal(await p.locator('#src').evaluate(el=>el.classList.contains('source-selecting')),false);
 const marked=await p.locator('#src .mbox').evaluate(el=>({x:parseFloat(el.style.left)/100,y:parseFloat(el.style.top)/100,w:parseFloat(el.style.width)/100,h:parseFloat(el.style.height)/100}));
 assert.ok(Math.abs(marked.x-(x-q.x)/q.width)<.003);assert.ok(Math.abs(marked.w-100/q.width)<.003);assert.ok(Math.abs(marked.h-70/q.height)<.003);
 await p.locator('#src [data-mark-cancel]').click();
 const prevented=await sc.evaluate(el=>{const e=new WheelEvent('wheel',{ctrlKey:true,deltaY:-12,bubbles:true,cancelable:true,clientX:el.getBoundingClientRect().x+200,clientY:el.getBoundingClientRect().y+200});el.dispatchEvent(e);return e.defaultPrevented;});assert.ok(prevented);assert.notEqual(await scale.textContent(),'150%');
 await openMenu();await fit.click();assert.equal(await scale.textContent(),'100%');const reset=await geometry();assert.ok(Math.abs(reset.w-before.w)<2);assert.equal(reset.scroll,0);
 await plus.click();await p.keyboard.press('Escape');assert.equal(await menu.getAttribute('aria-expanded'),'false');await p.mouse.move(800,500);await p.screenshot({path:process.env.ZOOM_SCREENSHOT||'/tmp/knotera-source-zoom.png'});
 await p.setViewportSize({width:390,height:844});await p.waitForTimeout(400);await p.locator('#foldBtn').click();const mobileBar=await p.locator('#outhead').boundingBox(),mobileView=await p.locator('#outscroll').boundingBox();assert.ok(mobileView.y+mobileView.height<=mobileBar.y+1,'phone footer must not cover source');const outer=p.locator('#outhead [data-source-zoom="fit"]');await p.locator('#outhead [data-source-menu]').click();await outer.waitFor();assert.equal(await p.locator('#outhead [data-source-scale]').textContent(),'125%');
 assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);await outer.click();assert.equal(await p.locator('#outhead [data-source-scale]').textContent(),'100%');await p.keyboard.press('Escape');await p.locator('#outer [data-unfold]').click();await p.locator('#yhead').waitFor();await p.locator('#foldBtn').click();await p.waitForTimeout(500);await p.locator('#outscroll .pgc img').evaluateAll(async imgs=>{await Promise.all(imgs.filter(im=>{const r=im.getBoundingClientRect();return r.bottom>0&&r.top<innerHeight;}).map(im=>im.decode().catch(()=>{})));});await p.screenshot({path:'/tmp/knotera-source-tools-phone.png'});assert.deepEqual(errors,[]);
 console.log('Source toolbar and zoom passed: reserved footer, collapsed menu, selection hiding, independent geometry, anchor, pan, box coordinates, pinch, reset, phone; no browser errors');
}finally{await b.close();}})().catch(e=>{console.error(e);process.exit(1)});
