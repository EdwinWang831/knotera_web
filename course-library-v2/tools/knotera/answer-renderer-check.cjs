const fs=require('fs'),vm=require('vm'),assert=require('node:assert/strict');
const root=require('node:path').resolve(__dirname,'../..')+'/';
const ctx={window:{markdownit:require(root+'vendor/markdown-it/markdown-it.min.js'),katex:require(root+'vendor/katex/katex.min.js')}};
vm.runInNewContext(fs.readFileSync(root+'assets/knotera/answer.js','utf8'),ctx);
const r=ctx.window.KnoteraAnswer.render;

assert.ok(r('## 标题').includes('<h2>'));
assert.ok(!r(String.raw`已知 \(\frac{1}`,true).includes('frac'));
assert.ok(!r('已知 $$x^',true).includes('x^'));
assert.ok(!r('<script>alert(1)</script>').includes('<script>'));
assert.ok(r('`$x$`').includes('<code>$x$</code>'));
assert.ok(!r('[bad](javascript:alert(1))').includes('href='));
console.log('Renderer basics passed');
const sample=String.raw`## 思路
1. 设 \(x=e^{rt}\)。
2. 得到 $r^2+3r-28=0$。

\[
\begin{aligned}r_1&=4\\r_2&=-7\end{aligned}
\]
`;
for(let i=0;i<=sample.length;i++) assert.doesNotThrow(()=>r(sample.slice(0,i),true));
for(const delimiters of [['$', '$'],['$$','$$'],['\\(','\\)'],['\\[','\\]']]) {
 const tex=delimiters[0]+String.raw`\frac{1}{2}`;
 assert.ok(!r(tex,true).includes('frac'),'Unfinished math leaked');
 assert.ok(r(tex+delimiters[1],true).includes('class="katex"'));
}
assert.ok(r('```latex\nx^2 + y^2 = 1\n```').includes('katex-display'));
assert.ok(r('```js\nconst x = "$value";\n```').includes('$value'));
assert.ok(r(String.raw`$\undefinedcommand$`).includes('math-source'));
assert.ok(!r(String.raw`$\href{javascript:alert(1)}{click}$`).includes('href="javascript'));
assert.ok(!r('![x](https://example.com/tracker)').includes('<img'));
assert.ok(r(String.raw`代价为 \$20，保留转义符`).includes('$20'));
console.log('Streaming delimiters, code/math fences, invalid formulas and unsafe content passed');

// ---------- layout: the components the model chose ----------
// The server reads answers with classroom/layout.py; tests/fixtures/layout_cases.json holds what it finds in each case,
// and this reader must find the same (the file is the backend's: skipped where it is not in the tree).
const A=ctx.window.KnoteraAnswer, plainJSON=v=>JSON.parse(JSON.stringify(v));
const casesFile=root+'tests/fixtures/layout_cases.json';
const cases=fs.existsSync(casesFile)?JSON.parse(fs.readFileSync(casesFile,'utf8')):[];
for(const c of cases){
  const blocks=A.blocks(c.text).map(b=>({name:b.name,title:b.title,closed:b.closed,read:A.read(b.name,b.lines)}));
  assert.deepEqual(plainJSON(blocks),c.blocks,c.name);
  const shown=plainJSON(blocks.filter(b=>b.read.usable).map(b=>b.name));   // arrays from the renderer's own context
  assert.deepEqual(shown,c.summary.components,c.name);
  // what the page draws is what was read: one component each, quiz and next included under the latest answer
  const html=r(c.text,false,{quotes:[{n:[1],page:2,quote:'q'}],choices:{},answerable:true,last:true});
  assert.equal((html.match(/class="lay /g)||[]).length,shown.length,c.name+': drawn');
  for(let i=0;i<=c.text.length;i+=3) assert.doesNotThrow(()=>r(c.text.slice(0,i),true),c.name+' streaming');
}
console.log(cases.length?`Layout: ${cases.length} cases read as the server reads them`:'Layout: no shared cases in this tree, skipped');
const laid=String.raw`前言 [[1]]
::steps
## 第一步 [[1]]
推导一
## 第二步
推导二
::
::quiz
? 题目
- [ ] 错
- [x] 对
> 解析
::
::next
- 下一个
::`;
// the quiz key is never in the page as text, and a quiz is not shown while it is being written
assert.ok(!r(laid).includes('[x]') && !r(laid,true).includes('[x]'));
assert.ok(r(laid.slice(0,laid.indexOf('> 解析')),true).includes('正在出题'));
// options are disabled until the answer is written, and once answered: the right one and the explanation then show
assert.ok(r(laid,false,{answerable:true}).includes('data-choice="1">'));
assert.ok(r(laid,true).includes('data-choice="1" disabled'));
const answered=r(laid,false,{answerable:true,choices:{'0.0':0},last:true});
assert.ok(answered.includes('qopt wrong') && answered.includes('qopt right') && answered.includes('正确答案是 B') && answered.includes('问问为什么'));
assert.ok(r(laid,false,{answerable:true,choices:{'0.0':1},settle:true}).includes('data-settle'));
// [[n]]: linked to its verified quotation, a quiet mark while written, nothing for one that did not match, none in a button
const linked=r(laid,false,{quotes:[{n:[1],page:7,quote:'原文'}]});
assert.equal((linked.match(/data-quote="0"/g)||[]).length,2);
assert.ok(r(laid,true).includes('aref wait') && !r(laid,false,{quotes:[]}).includes('aref'));
assert.ok(!r('::next\n- 见 [[1]]\n::',false,{quotes:[{n:[1],page:1}],last:true}).includes('data-quote'));
// next questions only under the latest finished answer; steps fold to their conclusions
assert.ok(r(laid,false,{last:true}).includes('data-next="下一个"') && !r(laid,false,{last:false}).includes('data-next') && !r(laid,true,{last:true}).includes('data-next'));
assert.ok(r(laid,false,{folded:new Set(['steps0'])}).includes('lay steps folded') && r(laid,false,{folded:new Set(['steps0.1'])}).includes('step closed'));
// nothing the model writes becomes markup: not in a title, a condition, an option or a next question
const hostile='::conditions <img src=x onerror=alert(1)>\n- [x] <script>alert(1)</script> —— "x" onmouseover="y"\n::\n::next\n- "><img src=x>\n::\n::quiz\n? <b>q</b>\n- [x] <i>a</i>\n- [ ] b\n::';
const safe=r(hostile,false,{last:true,answerable:true});
assert.ok(!/<img|<script|<b>q|<i>|onmouseover="/.test(safe),safe);
// an excerpt or a search reads the answer without the markers or the quiz
assert.equal(A.plain(laid),'前言\n\n第一步\n推导一\n第二步\n推导二');
console.log('Layout components: streaming, quiz key and answers, quotation links, next questions, folding, escaping and plain text passed');
