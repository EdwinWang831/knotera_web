// Isolated local_server.py only: delete a marked conversation and a page conversation,
// reload, then restore the former from the shelf trash. Never use a production server.
const {webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict');
const base = process.env.KNOTERA_BASE || 'http://127.0.0.1:8797';
if (!/^http:\/\/(127\.0\.0\.1|localhost):/.test(base)) throw Error('local fixture server required');
(async () => {
  const browser = await webkit.launch();
  try {
    const p = await (await browser.newContext({viewport:{width:1380,height:820},reducedMotion:'reduce'})).newPage();
    const errors=[];p.on('pageerror',e=>errors.push(e.message));
    const get=async path=>(await p.request.get(base+path)).json();
    const post=async(path,json)=>{const r=await p.request.post(base+path,{data:json});assert.ok(r.ok(),await r.text());return r.json();};
    await p.goto(base+'/course-library-v2/knotera.html',{waitUntil:'networkidle'});
    const src=await p.locator('#src .dpage img').first().getAttribute('src');
    const doc=src.match(/documents\/([^/]+)\//)[1];
    const root=await post('/api/memory/ask',{doc_id:doc,page:1,question:'Delete linked question'});
    await post('/api/memory/ask',{doc_id:doc,page:1,question:'Child turn',parent_ask_id:root.id});
    await post('/api/memory/ask',{doc_id:doc,page:1,question:'Delete page question'});
    const mark={id:'trash-check-mark',page:1,color:'pink',comment:'Delete linked question',asks:[root.id],rects:[{x:.1,y:.2,w:.6,h:.08}]};
    assert.ok((await p.request.patch(base+`/api/documents/${doc}/reader-state`,{data:{ops:[{op:'put',annotation:mark}]}})).ok());
    await p.reload({waitUntil:'networkidle'});
    const card = text=>p.locator('.yn').filter({has:p.locator('.qhead',{hasText:text})});
    await card('Delete linked question').locator('.peekans').click();
    await card('Delete linked question').locator('[data-unmark]').click();
    await card('Delete linked question').waitFor({state:'detached'});
    await p.reload({waitUntil:'networkidle'});
    assert.equal(await card('Delete linked question').count(),0);
    assert.equal((await get('/api/memory/ask/history?doc_id='+doc)).items.length,1);
    await card('Delete page question').locator('.peekans').click();
    await card('Delete page question').locator('[data-unmark]').click();
    await card('Delete page question').waitFor({state:'detached'});
    await p.reload({waitUntil:'networkidle'});
    assert.equal(await card('Delete page question').count(),0);
    assert.equal((await get('/api/memory/ask/history?doc_id='+doc)).items.length,0);
    await p.locator('#shelfBtn').click();
    await p.locator('[data-sub="tr"]').click();
    const restore=p.locator('#subj li').filter({hasText:'Delete linked question'}).locator('[data-qrestore]');
    await restore.click();
    await p.waitForFunction(()=>document.body.classList.contains('home-on'));
    await p.waitForTimeout(600);
    assert.equal((await get('/api/memory/ask/history?doc_id='+doc)).items.length,2);
    assert.equal((await get(`/api/documents/${doc}/reader-state`)).annotations.filter(a=>a.id===mark.id).length,1);
    await p.goto(base+'/course-library-v2/knotera.html?trash-check=restored',{waitUntil:'networkidle'});
    await card('Delete linked question').waitFor();
    assert.equal(await card('Delete page question').count(),0);
    assert.deepEqual(errors,[]);
    console.log('Question trash passed: linked mark and followups, page thread, reload, trash restore; no browser errors');
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exit(1);});
