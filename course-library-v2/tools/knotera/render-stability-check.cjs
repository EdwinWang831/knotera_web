// Read-only browser regression: bounded image loading and recovery from interrupted rendering.
const {webkit,chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('node:fs'),assert=require('node:assert/strict');
const base=process.env.KNOTERA_BASE||'http://127.0.0.1:8871';
(async()=>{const browser=await(process.env.WEBKIT?webkit:chromium).launch(process.env.CHROMIUM_PATH?{executablePath:process.env.CHROMIUM_PATH}:{});
try{const page=await browser.newPage({viewport:{width:1440,height:960},reducedMotion:'no-preference'}),errors=[],requested=new Set();page.on('pageerror',e=>errors.push(e.message));if(process.env.DEBUG)page.on('console',m=>{if(m.type()==='error')console.log(m.text())});
await page.route('**/api/**',r=>['GET','HEAD'].includes(r.request().method())?r.continue():r.fulfill({status:200,json:{ok:true,saved:true}}));
// Small numbered fixture avoids downloading an entire private book during the stress check.
await page.route(/\/api\/documents\/[^/]+\/page\/\d+\.png/,r=>{requested.add(r.request().url());const n=r.request().url().match(/page\/(\d+)/)[1];return r.fulfill({contentType:'image/svg+xml',body:`<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="1414"><rect width="1000" height="1414" fill="white"/><text x="100" y="200" font-size="80">Page ${n}</text><path d="M100 300H900M100 400H900M100 500H900" stroke="black" stroke-width="10"/></svg>`});});
const html=fs.readFileSync(process.env.KNOTERA_HTML||'course-library-v2/knotera.html','utf8').replace('  useMaterial(D); setSubject();','  window.__renderCheck={S,V,MATS,switchTo,enterView,leaveView,getD:()=>D}; useMaterial(D); setSubject();');
await page.route('**/knotera.html*',r=>r.fulfill({contentType:'text/html',body:html}));
await page.goto(base+'/course-library-v2/knotera.html',{waitUntil:'domcontentloaded'});await page.waitForSelector('#scroller .dpage');await page.waitForTimeout(800);
const total=+(await page.locator('#scrub').getAttribute('aria-valuemax'));assert.ok(total>100,'Use a long material');
await page.locator('#foldBtn').click();await page.waitForTimeout(1300);await page.locator('#frameBtn').click();await page.waitForFunction(()=>document.body.classList.contains('viewing'));await page.waitForTimeout(500);
const initialRequests=requested.size;assert.ok(initialRequests<30,`Focused reading eagerly requested ${initialRequests}/${total} pages`);
for(const share of [.8,.1,.6,.98,.3]){const rail=await page.locator('#hair').boundingBox();await page.mouse.click(rail.x+.5,rail.y+rail.height*share);await page.waitForTimeout(600);
await page.waitForFunction(()=>{const win=document.querySelector('.fwin'),c=win.scrollTop+win.clientHeight/2,pages=[...win.querySelectorAll('.crop')],p=pages.find(p=>c<p.offsetTop+p.offsetHeight+18)||pages.at(-1),i=p.querySelector('img');return i.complete&&i.naturalWidth>0;});}
for(let i=0;i<4;i++){await page.setViewportSize({width:1360+i*20,height:920+i*5});await page.waitForTimeout(250);assert.ok(await page.locator('.fwin').isVisible());}
await page.locator('#vhead [data-frame-close]').click();await page.waitForFunction(()=>document.getElementById('focus').hidden&&!window.__renderCheck.V.busy);
// A cancelled fade must restore opacity and permit the next switch.
const cancelled=await page.evaluate(async()=>{const r=window.__renderCheck,old=r.getD(),target=Object.values(r.MATS).find(m=>m!==old),stage=document.getElementById('stage'),promise=r.switchTo(target);setTimeout(()=>stage.getAnimations().forEach(a=>a.cancel()),80);await promise;return {same:r.getD()===old,opacity:getComputedStyle(stage).opacity};});assert.equal(cancelled.opacity,'1');assert.ok(cancelled.same);
// A material render failure after the fade must retain a readable previous material.
const failed=await page.evaluate(async()=>{const r=window.__renderCheck,old=r.getD(),target=Object.values(r.MATS).find(m=>m!==old),src=target.src;target.src=()=>{throw new Error('Injected image source failure')};try{await r.switchTo(target)}catch(e){}finally{target.src=src}return {same:r.getD()===old,opacity:getComputedStyle(document.getElementById('stage')).opacity};});assert.equal(failed.opacity,'1');assert.ok(failed.same);
// Failure inside a requestAnimationFrame must settle the transition and show the source.
await page.evaluate(async()=>{const r=window.__renderCheck;r.S.p=1;r.S.cam=1;const promise=r.enterView(true),v=r.V.obj;if(v)v.set=()=>{throw new Error('Injected focus exit failure')};await promise;if(r.V.obj)await r.leaveView(true);});
assert.equal(await page.locator('#device').evaluate(e=>getComputedStyle(e).visibility),'visible');assert.equal(await page.evaluate(()=>window.__renderCheck.V.busy),false);
// A subsequent real switch must still work.
const switched=await page.evaluate(async()=>{const r=window.__renderCheck,old=r.getD(),target=Object.values(r.MATS).find(m=>m!==old);await r.switchTo(target);return r.getD()===target;});assert.ok(switched);await page.waitForTimeout(400);assert.equal(await page.locator('#stage').evaluate(e=>getComputedStyle(e).opacity),'1');assert.deepEqual(errors,[]);
console.log(`PASS: ${process.env.WEBKIT?'WebKit':'Chromium'}, focus requests ${initialRequests}/${total}, long jumps, resize, cancelled fade, failed render rollback, frame exception recovery, subsequent switch`);
}finally{await browser.close()}})().catch(e=>{console.error(e);process.exit(1)});
