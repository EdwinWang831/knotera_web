// Read-only UI regression for collapsed previews; fixtures live only inside this browser.
const {webkit,chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright'),fs=require('node:fs'),assert=require('node:assert/strict');
const base=process.env.KNOTERA_BASE||'http://127.0.0.1:8871';
(async()=>{const browser=await(process.env.WEBKIT?webkit:chromium).launch(process.env.CHROMIUM_PATH?{executablePath:process.env.CHROMIUM_PATH}:{});
try{const page=await browser.newPage({viewport:{width:1440,height:960},reducedMotion:'reduce'}),errors=[];page.on('pageerror',e=>errors.push(e.message));await page.route('**/api/**',r=>['GET','HEAD'].includes(r.request().method())?r.continue():r.fulfill({status:200,json:{ok:true,saved:true}}));
const html=process.env.KNOTERA_HTML?fs.readFileSync(process.env.KNOTERA_HTML,'utf8'):await(await page.request.get(base+'/course-library-v2/knotera.html')).text();
await page.route('**/knotera.html*',r=>r.fulfill({contentType:'text/html',body:html.replace('  useMaterial(D); setSubject();','  window.__previewCheck={S,setPage,scrollToPage,renderCompanion,getD:()=>D}; useMaterial(D); setSubject();')}));
if(process.env.ANSWER_JS)await page.route('**/assets/knotera/answer.js*',r=>r.fulfill({contentType:'application/javascript',body:fs.readFileSync(process.env.ANSWER_JS)}));
await page.goto(base+'/course-library-v2/knotera.html',{waitUntil:'domcontentloaded'});await page.waitForSelector('#scroller .dpage');await page.waitForTimeout(300);
const cases=[
 {name:'long heading equation',body:String.raw`## 求 $\lim_{\substack{x \to +\infty \\ y \to +\infty}}(x^2+y^2)\,e^{-(x+y)}$ 的极限

这是完整证明。`,math:true},
 {name:'inline parentheses',body:String.raw`先用 \(\frac{x^2+y^2}{e^{x+y}}\) 表示题目，再给出 **证明**。`,math:true},
 {name:'display equation first',body:String.raw`$$\sum_{i=1}^{n} i = \frac{n(n+1)}{2}$$

下面开始证明。`,math:true},
 {name:'latex fence first',body:'```latex\n\\frac{x+1}{y+1}\n```\n\n证明步骤。',math:true},
 {name:'plain heading and emphasis',body:'## 一个清晰的证明\n\n下面使用 **夹逼定理**。'},
 {name:'invalid equation',body:String.raw`尝试 $\notARealCommand{x}$ 后继续解释。`,invalid:true},
 {name:'unfinished equation',body:String.raw`正在推导 $\frac{x^2+y^2}{`},
 {name:'link and hostile HTML',body:'[证明说明](https://example.com) 与 <img src=x onerror="window.__badPreview=true">',safe:true}
];
const seed=async body=>{await page.evaluate(body=>{const r=window.__previewCheck,D=r.getD(),n=D.pages[0];D.marks=[{id:'preview-fixture',page:n,color:'pink',comment:'给我写一个清晰的证明过程',rects:[{x:.2,y:.08,w:.4,h:.04}]}];r.S.qa['preview-fixture']=[{q:'给我写一个清晰的证明过程',a:body}];r.S.pageQ={};r.S.open=null;r.setPage(n);r.scrollToPage(n,false);r.renderCompanion();},body);await page.waitForTimeout(100);};
for(const fixture of cases){await seed(fixture.body);const ex=page.locator('#yours .peekans .ex');await ex.waitFor();const visible=await ex.evaluate(e=>{const c=e.cloneNode(true);c.querySelectorAll('.katex-mathml').forEach(e=>e.remove());return c.textContent;});assert.ok(!visible.includes('##'),fixture.name+' exposed heading syntax');assert.ok(!/\\(?:lim|frac|substack|notARealCommand)/.test(visible),fixture.name+' exposed TeX source');assert.equal(await ex.locator('.math-source').count(),0);if(fixture.math)assert.ok(await ex.locator('.katex').count(),fixture.name+' must render a complete equation');if(fixture.safe){assert.equal(await ex.locator('a,img,script').count(),0);assert.equal(await page.evaluate(()=>!!window.__badPreview),false);}
const fit=await ex.evaluate(e=>{const r=e.getBoundingClientRect(),p=e.closest('button').getBoundingClientRect();return r.right<=p.right+1;});assert.ok(fit,fixture.name+' overflows the preview button');
if(fixture.name==='long heading equation'){await page.screenshot({path:process.env.PREVIEW_SCREENSHOT||'/tmp/knotera-answer-preview.png'});await page.locator('#yours .peekans').click();await page.waitForTimeout(600);assert.ok(await page.locator('#yours .yn.open .atext h2').count());assert.ok(await page.locator('#yours .yn.open .atext .katex').count());assert.equal(await page.evaluate(()=>window.__previewCheck.S.qa['preview-fixture'][0].a),fixture.body,'Preview must not rewrite stored answer');}
}
assert.deepEqual(errors,[]);console.log(`PASS ${process.env.WEBKIT?'WebKit':'Chromium'}: collapsed long formula, Markdown headings, both math delimiters, display/fenced math, invalid/unfinished formula, safe links/HTML, clipping, expanded answer unchanged`);
}finally{await browser.close()}})().catch(e=>{console.error(e);process.exit(1)});
