const assert = require('node:assert/strict');
const {create} = require('../assets/knotera/question-follow.js');
let time = 0, count = 0, jobs = new Map(), id = 'a', blocked = false;
let ranges = [{top:100, bottom:250}], view = {top:0, bottom:500}, closes = [];
const clock = {now:()=>time, set:(f,ms)=>{jobs.set(++count,{f,at:time+ms});return count;}, clear:n=>jobs.delete(n)};
const tick = ms => {
  const end = time + ms;
  for (;;) {
    const entry = [...jobs].sort((a,b)=>a[1].at-b[1].at)[0];
    if (!entry || entry[1].at > end) break;
    time=entry[1].at; jobs.delete(entry[0]); entry[1].f();
  }
  time=end;
};
const follow = create({clock, current:()=>id, viewport:()=>view, ranges:()=>ranges,
  blocked:()=>blocked, collapse:x=>{closes.push(x);id=null;}});
follow.sync();
// The whole passage must leave, including later rectangles and the buffer.
view={top:260,bottom:760};follow.sourceMoved();tick(1000);assert.deepEqual(closes,[]);
view={top:300,bottom:800};follow.sourceMoved();tick(200);
view={top:250,bottom:750};follow.sourceMoved();tick(500);assert.deepEqual(closes,[]);
view={top:300,bottom:800};follow.sourceMoved();tick(349);assert.deepEqual(closes,[]);
tick(1);assert.deepEqual(closes,['a']);
// Returning does not reopen, and new offscreen questions wait to be seen.
view={top:0,bottom:500};follow.sourceMoved();tick(1000);assert.equal(id,null);
id='b';view={top:800,bottom:1300};follow.sync();follow.sourceMoved();tick(1000);assert.deepEqual(closes,['a']);
view={top:0,bottom:500};follow.sourceMoved();
// Upward departure is symmetric; answer interaction delays a pending close.
view={top:-700,bottom:50};follow.sourceMoved();tick(200);follow.interact();tick(1100);assert.deepEqual(closes,['a']);
blocked=true;tick(1000);assert.deepEqual(closes,['a']);blocked=false;tick(250);assert.deepEqual(closes,['a','b']);
// Changing the current card cancels stale timers.
id='c';view={top:0,bottom:500};follow.sync();view={top:400,bottom:900};follow.sourceMoved();
id='d';view={top:0,bottom:500};follow.sync();tick(2000);assert.deepEqual(closes,['a','b']);
ranges=[{top:100,bottom:120},{top:700,bottom:720}];view={top:680,bottom:1180};follow.sourceMoved();tick(600);assert.equal(id,'d');
// Reading only the right side cannot arm a close, even if geometry changes.
view={top:1000,bottom:1500};follow.interact();tick(2000);assert.equal(id,'d');
follow.sourceMoved();tick(350);assert.equal(id,null);
assert.deepEqual(closes,['a','b','d']);
assert.equal(jobs.size,0);
console.log('Question-follow checks passed: whole passage, hysteresis, dwell, both directions, interaction pause, stale timers, manual reopen and independent answer navigation.');
