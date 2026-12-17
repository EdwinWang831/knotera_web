// Local fixture only: complete translation/caching plus selection and independent scrolling.
const {webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict'), fs = require('fs'), path = require('path');
const base = process.env.KNOTERA_BASE || 'http://127.0.0.1:8797';
if (!/^http:\/\/(127\.0\.0\.1|localhost):/.test(base)) throw Error('local fixture required');
(async()=>{
 const browser=await webkit.launch();
 try {
  const p=await browser.newPage({viewport:{width:1380,height:900},reducedMotion:'reduce'});
  const errors=[];p.on('pageerror',e=>errors.push(e.message));
  const boot=await (await p.request.get(base+'/api/studia/bootstrap')).json();
  const m=boot.materials.find(m=>m.title==='极限讲义'); assert.ok(m);
  const hash='#m'+m.material_id.slice(0,10);
  await p.goto(base+'/course-library-v2/knotera.html'+hash,{waitUntil:'networkidle'});
  await p.locator('#comp [data-translation-view="translation"]').click();
  await p.locator('[data-translate-page]').click();
  await p.locator('.translation-block').first().waitFor({timeout:30000});
  assert.ok(await p.locator('[data-translate-cancel]').count());
  await p.locator('[data-translate-cancel]').click();
  await p.locator('[data-translate-retry]').waitFor();
  assert.ok(await p.locator('.translation-block').count()>0);
  await p.locator('[data-translate-retry]').click();
  await p.reload({waitUntil:'domcontentloaded'});
  await p.locator('#comp [data-translation-view="translation"]').click();
  await p.locator('.translation-block').first().waitFor({timeout:30000});
  await p.locator('[data-translate-page]:not([disabled])').waitFor({timeout:30000});
  assert.ok(await p.locator('.translation-block').count()>5);
  assert.match(await p.locator('.translation-block').first().textContent(),/译文：极限/);
  const before=await p.locator('#scroller').evaluate(el=>el.scrollTop);
  await p.locator('.translation-scroll').hover(); await p.mouse.wheel(0,500); await p.waitForTimeout(250);
  assert.ok(await p.locator('.translation-scroll').evaluate(el=>el.scrollTop)>0);
  assert.equal(await p.locator('#scroller').evaluate(el=>el.scrollTop),before);
  await p.locator('.translation-block').nth(8).locator('[data-translation-locate]').click();
  await p.waitForTimeout(250);
  assert.ok(await p.locator('.translation-locator').count()>0);
  const afterLocate=await p.locator('#scroller').evaluate(el=>el.scrollTop);
  assert.ok(afterLocate>before);
  // Reloading does not need another model invocation; the server returns its saved page translation.
  await p.reload({waitUntil:'networkidle'});
  await p.locator('#comp [data-translation-view="translation"]').click();
  await p.locator('[data-translate-page]').click();
  await p.locator('.translation-status',{hasText:'已载入保存的译文'}).waitFor();
  await p.locator('#comp [data-translation-view="notes"]').click();
  await p.locator('#dockInput').waitFor();
  await p.locator('#scroller').evaluate(el=>el.scrollTop=0); await p.waitForTimeout(250);
  // The default box selection gets a translation action without creating a question or mark.
  const pageBox=await p.locator('#src .dpage[data-page="1"] .pgc').boundingBox();
  await p.mouse.move(pageBox.x+pageBox.width*.1,pageBox.y+pageBox.height*.135);
  await p.mouse.down();await p.mouse.move(pageBox.x+pageBox.width*.85,pageBox.y+pageBox.height*.22,{steps:8});await p.mouse.up();
  await p.locator('[data-mark-translate]').click();
  await p.locator('.translation-block').first().waitFor();
  await p.locator('[data-translate-page]:not([disabled])').waitFor({timeout:30000});
  assert.match(await p.locator('#comp header b').textContent(),/选区/);
  // Select real text and translate just that text.
  await p.locator('#srchead [data-select-mode]').click();
  await p.locator('#src .translation-text-layer span').first().waitFor();
  await p.locator('#src .translation-text-layer span').nth(1).evaluate(el=>{
    const r=document.createRange();r.selectNodeContents(el);const s=window.getSelection();s.removeAllRanges();s.addRange(r);
    el.dispatchEvent(new PointerEvent('pointerup',{bubbles:true}));
  });
  await p.locator('[data-mark-translate]').click();
  await p.locator('.translation-block').first().waitFor();
  await p.locator('[data-translate-page]:not([disabled])').waitFor({timeout:30000});
  assert.equal(await p.locator('.translation-block').count(),1);
  await p.locator('.translation-block details').click();
  assert.match(await p.locator('.translation-block .translation-original').textContent(),/Line 1/);
  const state=await (await p.request.get(base+`/api/documents/${m.document_id}/reader-state`)).json();
  assert.equal((state.annotations||[]).length,0);
  // An explicit question from the translated paragraph carries its server-issued source reference.
  const request=p.waitForRequest(r=>r.url().endsWith('/api/memory/ask/stream'));
  await p.locator('[data-translation-ask="0"][data-action="wording"]').click();
  const body=(await request).postDataJSON();assert.ok(body.translation_ref);assert.match(body.question,/译法/);
  await p.waitForFunction(()=>document.querySelector('#yours .atext')?.textContent.includes('极限与路径无关'),null,{timeout:30000});
  await p.waitForFunction(()=>!document.querySelector('#island.live'),null,{timeout:30000});
  await p.locator('#comp [data-translation-view="translation"]').click();

  const out=process.env.ARTIFACT_DIR||'/tmp/knotera-translation';fs.mkdirSync(out,{recursive:true});
  await p.screenshot({path:path.join(out,'translation-desktop.png')});
  await p.setViewportSize({width:390,height:844});await p.waitForTimeout(400);
  assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  assert.deepEqual(errors,[]);
  await p.screenshot({path:path.join(out,'translation.png')});
  console.log('Translation passed: progress/cancel/retry/refresh, translated paragraph question, persistent cache, independent scroll, locate, box and text selections, no new annotations, phone layout');
 } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
