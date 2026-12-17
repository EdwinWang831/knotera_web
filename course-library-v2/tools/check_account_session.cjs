// Exercise the real account page with controlled HTTP and network failures.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(process.argv[2] || path.join(__dirname, '../accounts/account.js'), 'utf8');
const user = {id:'test-user', email:'test@example.com', status:'approved', role:'user', legacy:false, created:1, worker_status:'ready', csrf:'test-csrf', settings:{weak:{provider:'dashscope',model:'test',configured:true},strong:{provider:'dashscope',model:'test',configured:true},mathpix:{configured:false,app_id:''}}};
const response = (status, value, html=false) => ({ok:status>=200&&status<300,status,json:async()=>{if(html)throw new SyntaxError('HTML response');return value;}});
const tick = () => new Promise(resolve=>setImmediate(resolve));
async function page(initial=response(200,user)) {
  const nodes = new Map(), intervals=[];
  let renderCount=0, draft='unsaved model key', handler=async()=>initial, requests=0;
  function node(selector) {
    if(nodes.has(selector))return nodes.get(selector);
    const value={dataset:{}, hidden:false, textContent:'', className:'', value:'dashscope', disabled:false, scrollWidth:0, clientWidth:0, scrollLeft:0, offsetLeft:0,
      parentElement:{scrollWidth:0,clientWidth:0}, addEventListener(){}, setAttribute(){}, removeAttribute(){}, reportValidity(){return true;},
      querySelector:s=>node(s), querySelectorAll:()=>[]};
    Object.defineProperty(value,'innerHTML',{get:()=>value.html||'',set:html=>{value.html=html;if(selector==='#app'){renderCount++;draft='';}}});
    value.elements=new Proxy({}, {get:(_,key)=>node(String(key))});
    nodes.set(selector,value);return value;
  }
  const document={querySelector:node,body:{dataset:{}},title:''};
  vm.runInNewContext(source,{document,location:{hash:'#models',pathname:'/account/'},history:{replaceState(){}},addEventListener(){},setInterval:(fn,ms)=>{intervals.push({fn,ms});return intervals.length;},clearInterval(){},FormData:class{},console,
    fetch:async url=>{if(url.endsWith('/status'))return response(200,{registration_enabled:true,reset_available:true});if(url.endsWith('/me')){requests++;return handler();}throw new Error('Unexpected request: '+url);}}, {filename:'account.js'});
  await tick();
  const poll=()=>intervals.find(t=>t.ms===10000).fn();
  return {document,node,poll,setHandler:fn=>{handler=fn;},requests:()=>requests,renders:()=>renderCount,setDraft:v=>{draft=v;},draft:()=>draft};
}
(async()=>{
  const p=await page();assert.equal(p.document.body.dataset.view,'account');
  p.setDraft('unsaved model key');const renders=p.renders();
  for(const failure of [async()=>response(502,null,true),async()=>{throw new TypeError('network offline');},async()=>response(503,{detail:'restarting'}),async()=>response(403,{detail:'operation denied'})]) {
    p.setHandler(failure);await p.poll();assert.equal(p.document.body.dataset.view,'account');assert.equal(p.renders(),renders);assert.equal(p.draft(),'unsaved model key');assert.doesNotMatch(p.node('#message').textContent,/登录已过期/);
  }
  p.setHandler(async()=>response(200,user));await p.poll();assert.equal(p.node('#message').hidden,true);assert.equal(p.draft(),'unsaved model key');
  // A delayed check must not start an overlapping request.
  let resolve;const pending=new Promise(r=>{resolve=r;});p.setHandler(()=>pending);const checking=p.poll();const requests=p.requests();await p.poll();assert.equal(p.requests(),requests);resolve(response(200,user));await checking;
  // Actual authentication failure still requires sign-in, including non-JSON 401s.
  p.setHandler(async()=>response(401,null,true));await p.poll();assert.equal(p.document.body.dataset.view,'auth');assert.match(p.node('#message').textContent,/登录已过期/);
  const closedRequests=p.requests();await p.poll();assert.equal(p.requests(),closedRequests);
  // Initial server/network failures offer retry rather than claiming logout.
  const recovering=await page(response(502,null,true));assert.equal(recovering.document.body.dataset.view,'connecting');recovering.setHandler(async()=>response(200,user));await recovering.poll();assert.equal(recovering.document.body.dataset.view,'account');assert.equal(recovering.node('#message').hidden,true);
  const signedOut=await page(response(401,{detail:'sign in'}));assert.equal(signedOut.document.body.dataset.view,'auth');
  // A genuine account switch replaces old-account forms instead of reusing them.
  const switched=await page();switched.setDraft('old account key');switched.setHandler(async()=>response(200,{...user,id:'another-user'}));await switched.poll();assert.equal(switched.draft(),'');
  console.log('Account session regression passed: transient failures, recovery, form preservation, real 401, initial retry, request concurrency, and account switching.');
})().catch(e=>{console.error(e);process.exitCode=1;});
