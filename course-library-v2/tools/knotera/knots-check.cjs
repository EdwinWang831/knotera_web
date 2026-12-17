// 结 in the browser: the subject's knots, AI 打结, a knot's threads and loose threads, renaming, a ghost tied,
// a 联系 mark tied from the reader and a jump through a knot into another material; phone width.
// Run against `python tools/local_server.py --data /tmp/knotera-knots --port 8871 --knots` (it changes that data).
const pw=require(process.env.PLAYWRIGHT_MODULE||'playwright'),engine=process.env.WEBKIT?pw.webkit:pw.chromium;
const assert=require('node:assert/strict');
const base=process.env.KNOTERA_BASE||'http://127.0.0.1:8871';
if(!/^http:\/\/(127\.0\.0\.1|localhost):/.test(base))throw Error('Local fixture required');
const shots=process.env.SHOTS||'/tmp';
(async()=>{const b=await engine.launch();try{
 const p=await b.newPage({viewport:{width:1380,height:900},reducedMotion:'reduce'}),errors=[];p.on('pageerror',e=>errors.push(e.message));
 const api=(path,init)=>p.evaluate(async([path,init])=>(await fetch(path,init)).json(),[path,init]);
 const load=async hash=>{await p.goto('about:blank');await p.goto(base+'/course-library-v2/knotera.html'+hash,{waitUntil:'networkidle'});};
 const subject=async()=>{if(!await p.locator('#home').isVisible())await p.locator('#shelfBtn').click();
  await p.locator('.sring',{hasText:'数学分析'}).evaluate(el=>el.click());await p.locator('#subj h2',{hasText:'数学分析'}).waitFor();
  await p.locator('[data-sview="knots"]').click();await p.locator('#subj .klist').first().waitFor();};
 const sub=p.locator('#subj'),card=p.locator('#knot'),row=name=>sub.locator('.krow',{hasText:name}).first();
 await load('#home');await subject();
 assert.match(await sub.locator('.smeta').textContent(),/2 个结 · 1 个系紧了 · 1 个虚结/);
 assert.equal(await sub.locator('.knet .knode').count(),3,'two knots and a ghost in the net');
 assert.equal(await sub.locator('.knet .kedge').count(),1,'一致收敛 and M 判别法 share a page');
 assert.equal(await row('M 判别法').locator('.ksun').count(),1,'a tight knot holds the sun');
 // AI 打结: proposals are previews until tied
 await sub.locator('[data-ksuggest]').click();await sub.locator('.ksug').nth(1).waitFor();
 assert.deepEqual(await sub.locator('.ksh b').allTextContents(),['逐项求导','连续性']);
 await sub.locator('.ksug',{hasText:'连续性'}).locator('[data-ksno]').click();
 await sub.locator('[data-ksyes="0"]').click();await row('逐项求导').waitFor();
 assert.equal(await sub.locator('.ksug').count(),0);assert.match(await sub.locator('.kai span').textContent(),/11 个知识点都系在结上了/);
 await p.screenshot({path:shots+'/knotera-knots-subject.png'});
 // one knot: 学 练 懂, threads by kind of material, the question on its pages, loose threads
 await row('一致收敛').click();await card.locator('.kloop').waitFor();
 assert.deepEqual(await card.locator('.kloop li').evaluateAll(ls=>ls.map(l=>l.className.trim())),['on','on','warn']);
 assert.deepEqual(await card.locator('section h3:has(> i)').allTextContents(),['教材 · 2 页','板书 · 1 页','课件 · 2 页','习题与试卷 · 2 页','笔记 · 1 页']);
 assert.match(await card.locator('.qlist').textContent(),/为什么 x\^n/);
 assert.match(await card.textContent(),/提到「一致收敛」但还没系上的 4 页/);
 await card.locator('[data-ktie="0"]').click();await card.locator('text=提到「一致收敛」但还没系上的 3 页').waitFor();
 assert.equal(await card.locator('.kgo em',{hasText:'你系上的'}).count(),1,'the loose thread is tied by hand');
 await card.locator('.kgo',{hasText:'判断函数列是否一致收敛'}).hover();await card.locator('.kgo',{hasText:'判断函数列是否一致收敛'}).locator('xpath=..').locator('[data-kcut]').click();
 await card.locator('text=习题与试卷 · 1 页').waitFor();
 await p.screenshot({path:shots+'/knotera-knots-card.png'});
 // renaming keeps the old name: the note's [[一致收敛]] still arrives
 await card.locator('.kmanage summary').click();await card.locator('[data-krename] input').fill('一致收敛（函数列）');await card.locator('[data-krename] button').click();
 await card.locator('.kname',{hasText:'一致收敛（函数列）'}).waitFor();
 assert.match(await card.locator('header span').textContent(),/也叫 一致收敛、一致收敛性/);
 assert.equal(await card.locator('section h3',{hasText:'笔记 · 1 页'}).count(),1);
 await p.keyboard.press('Escape');assert.equal(await card.isHidden(),true);
 // a ghost made a knot
 await sub.locator('[data-ktieghost="Dini 定理"]').click();await card.locator('.kname',{hasText:'Dini 定理'}).waitFor();
 await card.locator('[data-kclose]').click();await row('Dini 定理').waitFor();assert.equal(await sub.locator('[data-kghost]').count(),0);
 // reading: a 联系 mark offers the knots, the one chosen is written as [[名]] and shows over the page
 const lib=await api('/api/library'),slides=lib.subjects.find(s=>s.name==='数学分析').materials.find(m=>m.category==='slides');
 await api(`/api/documents/${slides.document_id}/reader-state`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({ops:[{op:'page',page:2},{op:'put',annotation:{id:'check-link',page:2,color:'blue',x:.1,y:.3,w:.5,h:.06,quote:'Σ sin(nx)/n²',comment:''}}]})});
 await load('#m'+slides.id.slice(0,10));await p.locator('[data-kchip]').first().waitFor();
 assert.equal(await p.locator('[data-kchip]').first().textContent(),'M 判别法','the knot through this page first');
 assert.match(await p.locator('#yhead').textContent(),/结 M 判别法/);
 await p.locator('[data-kchip]',{hasText:'一致收敛（函数列）'}).click();
 await p.locator('#yours .klink',{hasText:'一致收敛（函数列）'}).waitFor();await p.locator('#yhead .klink',{hasText:'一致收敛（函数列）'}).waitFor();
 await p.screenshot({path:shots+'/knotera-knots-reader.png'});
 // through the knot into another material
 await p.locator('#yhead .klink',{hasText:'M 判别法'}).click();await card.locator('.kloop').waitFor();
 await card.locator('.kgo',{hasText:'用 M 判别法证明一致收敛'}).click();await p.waitForFunction(()=>/习题/.test(document.querySelector('#subject')?.textContent||''));
 assert.equal(await card.isHidden(),true);assert.match(await p.locator('#yhead').textContent(),/结 .*M 判别法/);
 // phone
 await load('#home');await p.setViewportSize({width:390,height:844});await subject();
 assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
 await p.screenshot({path:shots+'/knotera-knots-phone.png'});
 assert.deepEqual(errors,[]);
 console.log('Knots passed: net and tightness, AI 打结 preview and tie, threads by kind, loose threads tied and points cut, rename keeps [[旧名]], ghost tied, 联系 mark tied in the reader, jump through a knot, phone width');
}finally{await b.close();}})().catch(e=>{console.error(e);process.exit(1)});
