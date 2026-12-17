// Disposable local_server.py fixture only. Real pointer gestures exercise the
// split, retained reading state and the reset-before-fold contract in both engines.
const {chromium, webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path');
const base = process.env.KNOTERA_BASE || 'http://127.0.0.1:8797';
if (!/^http:\/\/(127\.0\.0\.1|localhost):/.test(base)) throw Error('disposable local fixture required');
const out = process.env.ARTIFACT_DIR || '/tmp/knotera-resize-check'; fs.mkdirSync(out, {recursive:true});
(async () => {
 for (const [name, engine] of [['chromium',chromium], ['webkit',webkit]]) {
  const browser = await engine.launch();
  try {
   const context = await browser.newContext({viewport:{width:1440,height:960}});
   await context.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//,r=>r.abort());
   const p = await context.newPage(), errors=[];
   p.on('pageerror',e=>errors.push(e.message));
   await p.goto(base+'/course-library-v2/knotera.html', {waitUntil:'domcontentloaded'});
   await p.locator('#divider:not([hidden])').waitFor();
   const src = await p.locator('#src .dpage img').first().getAttribute('src');
   const doc = src.match(/documents\/([^/]+)\//)[1];
   const root = await (await p.request.post(base+'/api/memory/ask',{data:{doc_id:doc,page:2,question:'解释极限与连续的定义，并说明二者的关系。'}})).json();
   assert.ok(root.id,JSON.stringify(root));
   const mark={id:'resize-'+name,page:2,color:'pink',comment:'解释极限与连续',asks:[root.id],rects:[{x:.1,y:.32,w:.6,h:.18}]};
   assert.ok((await p.request.patch(base+`/api/documents/${doc}/reader-state`,{data:{ops:[{op:'put',annotation:mark}]}})).ok());
   await p.reload({waitUntil:'domcontentloaded'});
   const card=p.locator(`.yn[data-id="${mark.id}"]`);
   await card.locator('.peekans').click();
   await card.locator('.ans-in').evaluate(el=>el.insertAdjacentHTML('beforeend','<p>保留阅读中的回答：极限与路径无关，连续性要求极限等于函数值。</p>'.repeat(60)));
   await p.locator('#scroller').evaluate(el=>el.scrollTop=900);
   await p.waitForTimeout(700);
   await card.locator('.ans').evaluate(el=>{el.scrollTop=160;el.dataset.retained='yes'});
   await p.locator('#dockInput').fill('尚未发送的问题');
   const read=()=>p.evaluate(()=>{
    const sc=document.getElementById('scroller'), y=sc.scrollTop+sc.clientHeight/2;
    const pages=[...sc.querySelectorAll('.dpage')], page=pages.filter(e=>e.offsetTop<=y).at(-1);
    return {page:page.dataset.page,fraction:(y-page.offsetTop)/parseFloat(page.style.height)};
   });
   const measure=()=>p.evaluate(()=>({left:parseFloat(document.getElementById('leafL').style.width),right:parseFloat(document.getElementById('leafR').style.width),angle:Math.abs(parseFloat(document.getElementById('leafR').style.transform.match(/-?[\d.]+/)[0])),value:+document.getElementById('divider').getAttribute('aria-valuenow')}));
   const drag=async ratio=>{
    const d=await p.locator('#divider').boundingBox(),dev=await p.locator('#device').boundingBox();
    await p.mouse.move(d.x+d.width/2,d.y+d.height/2);await p.mouse.down();
    await p.mouse.move(dev.x+dev.width*ratio,d.y+d.height/2,{steps:12});await p.mouse.up();await p.waitForTimeout(300);
   };
   const anchor=await read(), answerTop=await card.locator('.ans').evaluate(el=>el.scrollTop);
   await drag(.64); let m=await measure();assert.ok(Math.abs(m.left/(m.left+m.right)-.64)<.01,JSON.stringify(m));
   assert.equal(m.angle,0);assert.equal(await p.locator('#dockInput').inputValue(),'尚未发送的问题');
   assert.equal(await card.locator('.ans').getAttribute('data-retained'),'yes');
   assert.ok(Math.abs(await card.locator('.ans').evaluate(el=>el.scrollTop)-answerTop)<2,JSON.stringify({answerTop,after:await card.locator('.ans').evaluate(el=>el.scrollTop)}));
   let next=await read();assert.equal(next.page,anchor.page);assert.ok(Math.abs(next.fraction-anchor.fraction)<.004,JSON.stringify({anchor,next}));
   await drag(.36);m=await measure();assert.ok(Math.abs(m.left/(m.left+m.right)-.36)<.01,JSON.stringify(m));
   next=await read();assert.equal(next.page,anchor.page);assert.ok(Math.abs(next.fraction-anchor.fraction)<.004,JSON.stringify({anchor,next}));
   // Independent answer scrolling must remain independent after resizing.
   const sourceTop=await p.locator('#scroller').evaluate(el=>el.scrollTop), ab=await card.locator('.ans').boundingBox();
   await p.mouse.move(ab.x+ab.width/2,ab.y+ab.height/2);await p.mouse.wheel(0,140);await p.waitForTimeout(200);
   assert.equal(await p.locator('#scroller').evaluate(el=>el.scrollTop),sourceTop);
   await p.screenshot({path:path.join(out,name+'-resized.png')});
   const record=()=>p.evaluate(()=>{
    window.__splitFrames=[];
    const end=performance.now()+2500;
    const frame=()=>{const l=document.getElementById('leafL'),r=document.getElementById('leafR');window.__splitFrames.push({left:parseFloat(l.style.width),right:parseFloat(r.style.width),angle:Math.abs(parseFloat(r.style.transform.match(/-?[\d.]+/)[0]))});if(performance.now()<end)requestAnimationFrame(frame)};frame();
   });
   const checkFrames=async()=>{
    const frames=await p.evaluate(()=>window.__splitFrames);
    assert.ok(frames.some(f=>f.angle>1),'hinge did not turn');
    assert.ok(frames.some(f=>f.angle===0&&Math.abs(f.left-f.right)>20),'no centering stage');
    for(const f of frames.filter(f=>f.angle>.01))assert.ok(Math.abs(f.left-f.right)<1,'hinge turned before centering: '+JSON.stringify(f));
   };
   await record();await p.locator('#foldBtn').click();
   await p.waitForFunction(()=>document.body.classList.contains('folded'));await checkFrames();
   assert.ok(await p.locator('#divider').isHidden());
   await p.locator('#foldBtn').click();await p.waitForFunction(()=>document.getElementById('leafR').style.transform==='rotateY(0deg)');
   await p.waitForTimeout(700);m=await measure();assert.ok(Math.abs(m.left-m.right)<1);assert.equal(m.value,50);
   // Keyboard access and limits; separator arrows must not turn textbook pages.
   const pageBefore=await p.locator('#scrub').getAttribute('aria-valuenow');
   await p.locator('#divider').focus();await p.keyboard.press('ArrowRight');assert.equal((await measure()).value,52);
   assert.equal(await p.locator('#scrub').getAttribute('aria-valuenow'),pageBefore);
   await p.keyboard.press('End');assert.equal((await measure()).value,70);
   await p.keyboard.press('Home');assert.equal((await measure()).value,30);
   await p.keyboard.press('Enter');await p.waitForFunction(()=>document.getElementById('divider').getAttribute('aria-valuenow')==='50');
   await p.waitForTimeout(250);
   await drag(.61);await p.locator('#divider').dblclick();
   await p.waitForFunction(()=>document.getElementById('divider').getAttribute('aria-valuenow')==='50');await p.waitForTimeout(250);
   // A cancelled pointer resize restores the initial ratio and releases capture.
   const d=await p.locator('#divider').boundingBox();await p.mouse.move(d.x+d.width/2,d.y+d.height/2);await p.mouse.down();
   await p.mouse.move(d.x-150,d.y+d.height/2);await p.keyboard.press('Escape');await p.mouse.up();
   assert.equal((await measure()).value,50);assert.ok(!(await p.locator('body').getAttribute('class')).includes('resizing'));
   await drag(.63);await record();
   const h=await p.locator('#handle').boundingBox();await p.mouse.move(h.x+h.width/2,h.y+h.height/2);await p.mouse.down();
   await p.mouse.move(h.x-220,h.y+h.height/2,{steps:10});await p.waitForTimeout(450);await p.mouse.up();await p.waitForTimeout(1100);
   await checkFrames();m=await measure();assert.ok(Math.abs(m.left-m.right)<1);
   await p.setViewportSize({width:390,height:844});await p.waitForTimeout(350);assert.ok(await p.locator('#divider').isHidden());
   // A quick edge gesture released during recentering still folds after recentering.
   const fast=await context.newPage();fast.on('pageerror',e=>errors.push(e.message));
   await fast.goto(base+'/course-library-v2/knotera.html',{waitUntil:'domcontentloaded'});
   await fast.locator('#divider:not([hidden])').waitFor();await fast.locator('#divider').focus();await fast.keyboard.press('End');
   const fh=await fast.locator('#handle').boundingBox();await fast.mouse.move(fh.x+fh.width/2,fh.y+fh.height/2);await fast.mouse.down();
   await fast.mouse.move(fh.x-350,fh.y+fh.height/2,{steps:2});await fast.mouse.up();
   await fast.waitForFunction(()=>Math.abs(parseFloat(document.getElementById('leafR').style.transform.match(/-?[\d.]+/)[0]))>5);
   assert.ok(await fast.evaluate(()=>Math.abs(parseFloat(document.getElementById('leafL').style.width)-parseFloat(document.getElementById('leafR').style.width))<1));
   const reduced=await(await browser.newContext({viewport:{width:1200,height:800},reducedMotion:'reduce'})).newPage();
   reduced.on('pageerror',e=>errors.push(e.message));
   await reduced.goto(base+'/course-library-v2/knotera.html',{waitUntil:'domcontentloaded'});
   await reduced.locator('#divider:not([hidden])').waitFor();await reduced.locator('#divider').focus();await reduced.keyboard.press('End');
   await reduced.locator('#foldBtn').click();await reduced.waitForFunction(()=>document.body.classList.contains('folded'));
   assert.ok(await reduced.evaluate(()=>Math.abs(parseFloat(document.getElementById('leafL').style.width)-parseFloat(document.getElementById('leafR').style.width))<1));
   assert.deepEqual(errors,[]);
   console.log(name+': drag both directions, reading anchor, answer/draft retention, isolated scrolling, centre-before-button/edge-fold, keyboard limits and phone layout passed');
  } finally {await browser.close();}
 }
})().catch(e=>{console.error(e);process.exit(1)});
