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
  const sample=String.raw`## 解题思路

这两题都是**二阶常系数齐次线性方程**。先看特征根，再写通解。

### 第一步：写出特征方程

设 \(x(t)=e^{rt}\)，代入 $ax''+bx'+cx=0$，得到：

\[
ar^2+br+c=0.
\]

### 第二步：判断根的类型

1. **两个不同实根**：对应两个指数函数。
2. **重根**：第二项需要乘上 $t$。
3. **共轭复根**：使用正弦和余弦。

- 不要漏掉任意常数。
- 最后代回原方程检查。

---

### (a) 第一题

$$
r^2+3r-28=(r-4)(r+7)=0
$$

因此通解为：

\begin{aligned}
x(t)&=C_1e^{4t}+C_2e^{-7t}.
\end{aligned}

> 记住：二阶方程的通解通常包含两个任意常数。

| 判别式 | 根的类型 |
| --- | --- |
| $\Delta>0$ | 两个实根 |
| $\Delta=0$ | 重根 |

`;
  await p.route('**/api/studia/bootstrap',async route=>{
   const response=await route.fetch(),json=await response.json();
   for(const ask of json.asks||[]) if(ask.id===root.id) ask.answer=sample;
   await route.fulfill({response,json});
  });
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
  const text=card.locator('.atext');
  assert.equal(await text.locator('h2').count(),1);
  assert.equal(await text.locator('h3').count(),3);
  assert.equal(await text.locator('ol > li').count(),3);
  assert.equal(await text.locator('ul > li').count(),2);
  assert.equal(await text.locator('hr').count(),1);
  assert.ok(await text.locator('.katex').count()>=8);
  assert.equal(await text.locator('.katex-error').count(),0);
  assert.equal(await text.locator('table').count(),1);
  assert.ok(!/##|\*\*/.test(await text.innerText()));
  assert.ok(await text.evaluate(el=>el.scrollWidth<=el.clientWidth+1),'Answer overflows horizontally');
  await card.locator('.ans').evaluate(el=>el.scrollTop=0);
  await p.screenshot({path:process.env.ARTIFACT_DIR+'/answer-format.png'});
  m=await measure();
  assert.ok(m.bottom<=m.dockTop-8,JSON.stringify(m));
  assert.ok(m.answerScroll>m.answerHeight,JSON.stringify(m));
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
  await p.screenshot({path:process.env.ARTIFACT_DIR+'/answer-format-bottom.png'});
  await p.setViewportSize({width:1100,height:700});
  m=await measure();assert.ok(Math.abs(m.top-m.markTop)<2,JSON.stringify(m));
  assert.ok(m.bottom<=m.dockTop-8,JSON.stringify(m));
  await text.evaluate(el=>el.innerHTML=window.KnoteraAnswer.render('$$'+Array.from({length:50},(_,i)=>'x_{'+i+'}').join('+')+'=0$$'));
  const wide=await text.locator('.answer-math-block').evaluate(el=>({width:el.clientWidth,scroll:el.scrollWidth}));
  assert.ok(wide.scroll>wide.width,'Long formula should scroll locally');
  assert.ok(await text.evaluate(el=>el.scrollWidth<=el.clientWidth+1),'Long formula widened the answer');
  assert.deepEqual(errors,[]);
  console.log('Markdown and math integration passed. Safari: selected region/card tops aligned, scroll stays aligned, long answer clears dock and scrolls, resize and independent right scrolling (including both boundaries and whitespace) passed.');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
