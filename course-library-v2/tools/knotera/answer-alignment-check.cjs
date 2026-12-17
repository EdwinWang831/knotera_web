// Run only against the isolated local_server.py fixture.
const {webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict');
const base = process.env.KNOTERA_BASE || 'http://127.0.0.1:8797';
if (!/^http:\/\/(127\.0\.0\.1|localhost):/.test(base)) throw Error('local fixture server required');
(async()=>{
 const browser=await webkit.launch();
 try {
  const p=await(await browser.newContext({viewport:{width:1380,height:820},reducedMotion:'reduce'})).newPage();
  const errors=[];p.on('pageerror',e=>errors.push(e.message));
  await p.goto(base+'/course-library-v2/knotera.html',{waitUntil:'networkidle'});
  const src=await p.locator('#src .dpage img').first().getAttribute('src');
  const doc=src.match(/documents\/([^/]+)\//)[1];
  const root=await(await p.request.post(base+'/api/memory/ask',{data:{doc_id:doc,page:1,question:'讲一下这两道题'}})).json();
  assert.ok(root.id);
  const mark={id:'alignment-check',page:1,color:'pink',comment:'讲一下这两道题',asks:[root.id],rects:[{x:.1,y:.32,w:.6,h:.18}]};
  assert.ok((await p.request.patch(base+`/api/documents/${doc}/reader-state`,{data:{ops:[{op:'put',annotation:mark}]}})).ok());
  await p.reload({waitUntil:'networkidle'});
  const card=p.locator('.yn[data-id="alignment-check"]');
  await card.locator('.peekans').click();
  async function measure(){
   await p.waitForTimeout(1400);
   return p.evaluate(()=>{
    const c=document.querySelector('.yn[data-id="alignment-check"]'),a=c.querySelector('.ans');
    const h=document.querySelector('#src .hl[data-mark="alignment-check"]');
    return {top:c.getBoundingClientRect().top,markTop:h.getBoundingClientRect().top,bottom:c.getBoundingClientRect().bottom,dockTop:document.querySelector('#dock').getBoundingClientRect().top,answerHeight:a.clientHeight,answerScroll:a.scrollHeight};
   });
  }
  let m=await measure();assert.ok(Math.abs(m.top-m.markTop)<2,JSON.stringify(m));
  await card.locator('.ans-in').evaluate(el=>{el.insertAdjacentHTML('afterbegin','<p>常系数齐次线性微分方程：先写出特征方程，再求特征根，最后写出通解。</p>'.repeat(45));});
  await p.locator('#scroller').evaluate(el=>el.scrollTop+=15);
  m=await measure();
  assert.ok(Math.abs(m.top-m.markTop)<2,JSON.stringify(m));
  assert.ok(m.bottom<=m.dockTop-8,JSON.stringify(m));
  assert.ok(m.answerScroll>m.answerHeight+100,JSON.stringify(m));
  const sourceTop=await p.locator('#scroller').evaluate(el=>el.scrollTop);
  const answer=card.locator('.ans');
  const ab=await answer.boundingBox();
  await p.mouse.move(ab.x+ab.width/2,ab.y+ab.height/2);
  for(const [position,delta] of [[0,100],[0,-150],[999999,150]]) {
   await answer.evaluate((el,y)=>el.scrollTop=y,position);
   await p.mouse.wheel(0,delta);await p.waitForTimeout(350);
   assert.equal(await p.locator('#scroller').evaluate(el=>el.scrollTop),sourceTop,'Right answer wheel moved source');
   if(position===0&&delta>0) assert.ok(await answer.evaluate(el=>el.scrollTop>0),'Answer did not scroll');
  }
  // Right pane whitespace scrolls the open answer, never the source.
  await answer.evaluate(el=>el.scrollTop=0);
  await p.mouse.move(ab.x+ab.width/2,m.top-25);
  await p.mouse.wheel(0,120);await p.waitForTimeout(350);
  assert.ok(await answer.evaluate(el=>el.scrollTop>0));
  assert.equal(await p.locator('#scroller').evaluate(el=>el.scrollTop),sourceTop);
  await card.locator('.ans').evaluate(el=>el.scrollTop=el.scrollHeight);
  assert.ok(await card.locator('.ans').evaluate(el=>el.scrollTop>0));
  await p.screenshot({path:process.env.ARTIFACT_DIR+'/aligned-long-answer.png'});
  await p.setViewportSize({width:1100,height:700});
  m=await measure();assert.ok(Math.abs(m.top-m.markTop)<2,JSON.stringify(m));
  assert.ok(m.bottom<=m.dockTop-8,JSON.stringify(m));
  assert.deepEqual(errors,[]);
  console.log('Safari: selected region/card tops aligned, scroll stays aligned, long answer clears dock and scrolls, resize and independent right scrolling (including both boundaries and whitespace) passed.');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
