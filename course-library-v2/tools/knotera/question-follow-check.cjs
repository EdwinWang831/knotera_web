// Run against tools/local_server.py only. Question/answer fixtures are browser-local;
// real wheel gestures and the actual reader/controller exercise navigation and retention.
const {chromium,webkit}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const base=process.env.KNOTERA_BASE||'http://127.0.0.1:18799';
if(!/^http:\/\/(127\.0\.0\.1|localhost):/.test(base))throw Error('Disposable local fixture required');
const out=process.env.ARTIFACT_DIR||'/tmp/knotera-question-follow-check';fs.mkdirSync(out,{recursive:true});
(async()=>{
 for(const [name,engine] of [['chromium',chromium],['webkit',webkit]]){
  const browser=await engine.launch();
  try{
   const p=await browser.newPage({viewport:{width:1440,height:960},reducedMotion:process.env.MOTION?'no-preference':'reduce'}),errors=[];
   p.on('pageerror',e=>errors.push(e.message));
   await p.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//,r=>r.abort());
   await p.route('**/api/**',r=>['GET','HEAD'].includes(r.request().method())?r.continue():r.fulfill({status:200,json:{ok:true,saved:true}}));
   const source=await(await p.request.get(base+'/course-library-v2/knotera.html')).text();
   assert.ok(source.includes('question-follow.js'));
   const hook='  useMaterial(D); setSubject();';assert.ok(source.includes(hook));
   await p.route('**/knotera.html*',r=>r.fulfill({contentType:'text/html',body:source.replace(hook,'  window.__followCheck={S,G,Y,docY,pageTop,setPage,renderCompanion,getD:()=>D}; useMaterial(D); setSubject();')}));
   await p.goto(base+'/course-library-v2/knotera.html',{waitUntil:'domcontentloaded'});
   await p.locator('#scroller .dpage').first().waitFor();
   await p.evaluate(()=>{
    const c=window.__followCheck,D=c.getD(),n=D.pages[3];
    if(!D.live||D.pages.length<8)throw Error('12-page fixture required');
    D.marks=[{id:'follow-a',page:n,color:'pink',comment:'这道题',rects:[{x:.2,y:.45,w:.5,h:.18}]},
      {id:'follow-b',page:D.pages[4],color:'yellow',comment:'下一道题的批注',rects:[{x:.2,y:.25,w:.5,h:.03}]}];
    c.S.qa['follow-a']=[{q:'这道题',a:Array.from({length:70},(_,i)=>`第 ${i+1} 段，保留完整回答与阅读位置。`).join('\n\n')}];
    c.S.open=null;c.S.pageQ={};c.setPage(n);document.getElementById('scroller').scrollTop=c.docY(n,.45)-180;c.renderCompanion();
   });
   const card=p.locator('.yn[data-id="follow-a"]'),ans=card.locator('.ans'),input=card.locator('[data-follow] input');
   const open=async()=>{await card.locator('.peekans').click();await p.waitForTimeout(1350);};
   const moveSource=async(where)=>p.evaluate(where=>{
    const c=window.__followCheck,D=c.getD(),n=D.pages[3];
    document.getElementById('scroller').scrollTop=where==='home'?c.docY(n,.45)-180:where==='up'?0:c.docY(D.pages[4],.25)-180;
   },where);
   const isOpen=()=>card.evaluate(el=>el.classList.contains('open'));
   await open();await ans.evaluate(el=>{el.scrollTop=250;el.dataset.retained='yes';});
   await input.fill('未发送的追问');await input.evaluate(el=>el.blur());await p.waitForTimeout(1250);
   const y=(await card.boundingBox()).y,offset=await ans.evaluate(el=>el.scrollTop);
   const src=await p.locator('#scroller').boundingBox();await p.mouse.move(src.x+src.width*.5,src.y+src.height*.5);
   await p.mouse.wheel(0,100);await p.waitForTimeout(500);
   assert.ok(await isOpen(),'partially visible passage closed');assert.ok(Math.abs((await card.boundingBox()).y-y)<1);
   assert.equal(await ans.evaluate(el=>el.scrollTop),offset);
   // Sample rendered frames: fold in place without exposing the long answer,
   // then glide along the source thread without a scroll reset or overshoot.
   await p.evaluate(()=>{
    window.__smoothFrames=[];const start=performance.now();
    const sample=now=>{const c=window.__followCheck,el=document.querySelector('.yn[data-id="follow-a"]'),a=el.querySelector('.ans');
     window.__smoothFrames.push({time:now-start,phase:c.Y.release?.phase||null,y:c.Y.state['follow-a'].y,target:c.Y.state['follow-a'].top-c.Y.scroll-52,h:el.offsetHeight,answer:a.offsetHeight,body:document.getElementById('ybody').scrollTop});
     if(now-start<1800)requestAnimationFrame(sample);};requestAnimationFrame(sample);
   });
   await moveSource('away');await p.waitForTimeout(1900);assert.ok(!(await isOpen()),'departed passage stayed open');
   const frames=await p.evaluate(()=>window.__smoothFrames);
   fs.writeFileSync(path.join(out,name+'-collapse-frames.json'),JSON.stringify(frames,null,2));
   assert.ok(Math.max(...frames.map(f=>f.h))<=frames[0].h+2,'card height spiked during collapse');
   assert.ok(Math.max(...frames.map(f=>f.answer))<=frames[0].answer+2,'long answer escaped its viewport clamp');
   assert.ok(frames.every(f=>f.body===frames[0].body),'companion scroll jumped');
   if(process.env.MOTION){
    const fold=frames.filter(f=>f.phase==='fold'),glide=frames.filter(f=>f.phase==='glide');
    assert.ok(new Set(fold.map(f=>f.h)).size>=5,'collapse lacked intermediate rendered heights');
    assert.ok(fold.every(f=>Math.abs(f.y-fold[0].y)<.75),'card moved before folding');
    assert.ok(glide.length>5,'return to source lacked intermediate frames');
    assert.ok(glide.every(f=>f.y>=f.target-.75),'release overshot source anchor');
   }else {
    assert.ok(frames.every(f=>!f.phase),'reduced-motion mode animated the release');
    assert.equal(await ans.evaluate(el=>getComputedStyle(el).transitionDuration),'0s','reduced-motion mode animated the answer height');
   }
   assert.equal(await input.inputValue(),'未发送的追问');assert.equal(await ans.getAttribute('data-retained'),'yes');
   const b=await p.locator('.yn[data-id="follow-b"]').boundingBox();assert.ok(b.y>src.y&&b.y<src.y+src.height,'right side did not follow current passage');
   assert.ok((await p.locator('#yhead').textContent()).includes('你的第'));
   await p.screenshot({path:path.join(out,name+'-following.png')});
   await moveSource('home');await p.waitForTimeout(1100);assert.ok(!(await isOpen()),'scrolling back reopened answer');
   await open();assert.equal(await input.inputValue(),'未发送的追问');assert.ok(Math.abs(await ans.evaluate(el=>el.scrollTop)-offset)<2,'answer reading position lost');
   if(process.env.MOTION){
    await moveSource('away');await p.waitForFunction(()=>document.querySelector('.yn[data-id="follow-a"]')?.classList.contains('auto-closing'));
    await card.locator('.qhead').click();await p.waitForTimeout(1000);
    assert.ok(await isOpen(),'manual reopen did not cancel automatic collapse');
    assert.equal(await input.inputValue(),'未发送的追问');
    assert.ok(Math.abs(await ans.evaluate(el=>el.scrollTop)-offset)<2,'interrupted collapse lost answer position');
   }
   // Input remains editable even when the source leaves; release resumes pending follow.
   await input.focus();await moveSource('away');await p.waitForTimeout(1600);assert.ok(await isOpen(),'typing was interrupted');
   await input.fill('仍保留的追问');await input.evaluate(el=>el.blur());await p.waitForTimeout(2000);assert.ok(!(await isOpen()));
   await moveSource('home');await p.waitForTimeout(600);await open();
   // Selecting answer text also holds the pinned answer.
   await p.evaluate(()=>{const el=document.querySelector('.yn.open .atext'),r=document.createRange();r.selectNodeContents(el);const sel=getSelection();sel.removeAllRanges();sel.addRange(r);});
   await moveSource('away');await p.waitForTimeout(800);assert.ok(await isOpen(),'answer selection was interrupted');
   await p.evaluate(()=>getSelection().removeAllRanges());await p.waitForTimeout(1100);assert.ok(!(await isOpen()));
   await moveSource('home');await p.waitForTimeout(600);await open();
   // A right-side wheel pauses a pending close and cannot drag the source.
   await moveSource('away');await p.waitForTimeout(100);
   const sourceTop=await p.locator('#scroller').evaluate(el=>el.scrollTop),ab=await ans.boundingBox();
   await p.mouse.move(ab.x+ab.width/2,ab.y+ab.height/2);await p.mouse.wheel(0,160);await p.waitForTimeout(650);
   assert.ok(await isOpen(),'right-side scroll was interrupted');assert.equal(await p.locator('#scroller').evaluate(el=>el.scrollTop),sourceTop);
   await p.waitForTimeout(1000);assert.ok(!(await isOpen()));
   await moveSource('home');await p.waitForTimeout(600);await open();await moveSource('up');await p.waitForTimeout(1000);assert.ok(!(await isOpen()),'upward departure did not close');
   // A page question stays open until the entire page leaves, not just its top.
   await p.evaluate(()=>{const c=window.__followCheck,n=c.getD().pages[3];c.S.pageQ[n]=[{id:'follow-page',turns:[{q:'整页问题',a:'整页回答'}]}];document.getElementById('scroller').scrollTop=c.pageTop(n);c.S.open='follow-page';c.renderCompanion();});
   await p.locator('#scroller').evaluate(el=>el.scrollTop+=250);await p.waitForTimeout(600);
   assert.ok(await p.locator('.yn[data-id="follow-page"]').evaluate(el=>el.classList.contains('open')));
   await moveSource('away');await p.waitForTimeout(1000);assert.equal(await p.locator('.yn.open').count(),0);
   // Phone mode has no simultaneous source/answer panes and must not auto-close.
   await p.setViewportSize({width:390,height:844});await p.waitForTimeout(500);
   assert.deepEqual(errors,[]);
   console.log(name+': partial passage pinned, auto-collapse/current anchor, answer/draft/scroll retention, manual reopen, input/selection/wheel protection, isolated scroll and whole-page range passed');
  }finally{await browser.close();}
 }
})().catch(e=>{console.error(e);process.exit(1)});
