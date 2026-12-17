import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {hobbySegments} from '../../assets/knotera/hobby.mjs';
import {HOBBY_RENDERER, strokeGeometry} from '../../assets/knotera/ink-geometry.mjs';

let checks = 0;
const check = (name, fn) => {fn(); checks++; console.log(`ok ${checks} - ${name}`);};
const stroke = points => ({renderer: HOBBY_RENDERER, tool: 'pen', width: .004,
  points: points.map(([x, y, pressure = .5]) => ({x, y, pressure}))});
const numbers = path => (path.match(/-?\d+(?:\.\d+)?/g) || []).map(Number);
const bounds = path => {
  const values = numbers(path), xs = values.filter((_, i) => !(i % 2)), ys = values.filter((_, i) => i % 2);
  return {left: Math.min(...xs), right: Math.max(...xs), top: Math.min(...ys), bottom: Math.max(...ys)};
};

check('Hobby controls match the independent METAFONT/Python reference fixture', () => {
  // Control points from an independent METAFONT/Python reference.
  const points = [[0,0],[60,40],[40,90],[10,70],[30,50],[90,60],[50,10]].map(([x,y]) => ({x,y}));
  const expected = [[26.8016,-1.9855,51.5245,14.4964],[66.9438,60.8946,59.6567,84.3066],
    [25.07,94.3243,9.8501,84.5796],[10.1094,59.3583,19.1317,51.209],
    [50.7457,47.6921,70.4127,71.153],[133.9769,34.9595,84.0832,-27.4076]];
  hobbySegments(points).forEach((s,i) => [s.c1.x,s.c1.y,s.c2.x,s.c2.y]
    .forEach((v,j) => assert.ok(Math.abs(v - expected[i][j]) < .0001)));
});

check('straight two-knot spline has exact third-point controls', () => {
  const [s] = hobbySegments([{x:0,y:0},{x:30,y:60}]);
  assert.deepEqual(s.c1,{x:10,y:20}); assert.deepEqual(s.c2,{x:20,y:40});
});

check('duplicate and pressure-only knots do not divide by zero', () => {
  const s = stroke([[.1,.2,.1],[.1,.2,.9],[.1,.2,.7],[.4,.6,.8],[.4,.6,.9],[.8,.2,.3]]);
  const g = strokeGeometry(s,1400);
  assert.ok(g.path && !/NaN|Infinity/.test(g.path));
  assert.equal(g.center[0].pressure,.7); assert.equal(g.center.at(-1).pressure,.3);
});

check('single dot and all-coincident samples remain visible', () => {
  const s = stroke([[.4,.6,.5]]), dot = strokeGeometry(s,1400);
  assert.ok(dot.path.length > 30);
  assert.equal(strokeGeometry({...s,points:Array(20).fill(s.points[0])},1400).path,dot.path);
  const b = bounds(dot.path);assert.ok(b.right > b.left && b.bottom > b.top);
});

check('straight lines, reversals, tiny chords, corners and self-crossings stay finite', () => {
  for (const points of [
    [[0,0],[.5,.5],[1,1]], [[0,0],[.5,0],[0,0]],
    [[.1,.1],[.100000000001,.1],[.9,.9]], [[.1,.1],[.1,.9],[.9,.9]],
    [[0,0],[1,1],[0,1],[1,0],[0,0]], [[0,0],[.5,.5],[1,0]],
  ]) {
    const g = strokeGeometry(stroke(points),1400);
    assert.ok(g.path && !/NaN|Infinity/.test(g.path));
    assert.ok(g.center.every(p => [p.x,p.y,p.pressure].every(Number.isFinite)));
    assert.ok(numbers(g.path).every(v => Math.abs(v) < 3000));
  }
});

check('Hobby interpolates endpoints, knots and pressure through a curved path', () => {
  const s = stroke([[.1,.5,.1],[.5,.1,.9],[.9,.5,.3]]), g = strokeGeometry(s,1000);
  for(const p of s.points)assert.ok(g.center.some(q => Math.hypot(q.x-p.x*1000,q.y-p.y*1000)<1e-8));
  assert.deepEqual(g.center[0],{x:100,y:500,pressure:.1});
  assert.deepEqual(g.center.at(-1),{x:900,y:500,pressure:.3});
  assert.ok(g.center.some(p => p.x>150 && p.x<450 && p.y<500-(p.x-100)),'curve must differ from raw chord');
  assert.ok(g.center.every(p => p.pressure>=.1-1e-12 && p.pressure<=.9+1e-12));
});

check('new preview, committed stroke and JSON replay have identical geometry', () => {
  const s = stroke([[.1,.5,.2],[.3,.1,.8],[.7,.9,.3],[.9,.5,.6]]);
  const path = strokeGeometry(s,1400,false).path;
  assert.equal(path,strokeGeometry(s,1400,true).path);
  assert.equal(path,strokeGeometry(JSON.parse(JSON.stringify(s)),1400).path);
});

check('real pressure changes pen width while highlighter width stays constant', () => {
  const low = stroke([[.1,.5,.1],[.9,.5,.1]]), high = stroke([[.1,.5,.9],[.9,.5,.9]]);
  const thickness = s => {const b=bounds(strokeGeometry(s,1000).path);return b.bottom-b.top;};
  assert.ok(thickness(high)>thickness(low)*2);
  assert.equal(thickness({...low,tool:'highlighter'}),thickness({...high,tool:'highlighter'}));
});

check('untagged legacy strokes retain the pre-Hobby path byte for byte', () => {
  const s = {tool:'pen',width:.004,points:[{x:.1,y:.2,pressure:.1},{x:.2,y:.1,pressure:.5},
    {x:.4,y:.7,pressure:.9},{x:.6,y:.3,pressure:.4}]};
  // Captured using the original getStroke/options before the migration.
  assert.equal(createHash('sha256').update(strokeGeometry(s,1400).path).digest('hex'),
    'a2d46e6fec00ef0df012c631ecdc2612241859e060ba3abcb003893ac72c69a5');
  assert.equal(strokeGeometry(s,1400).center,null);
});

check('page aspect ratio transforms knots without CSS-size or DPR dependence', () => {
  const s = stroke([[.1,.2],[.5,.8],[.9,.3]]);
  for(const height of [600,1000,1400,2200]) {
    const g=strokeGeometry(s,height);
    for(const p of s.points)assert.ok(g.center.some(q=>Math.hypot(q.x/1000-p.x,q.y/height-p.y)<1e-10));
    assert.ok(!/NaN|Infinity/.test(g.path));
  }
});

check('maximum accepted sample count renders without recursion or nonfinite geometry', () => {
  const s=stroke(Array.from({length:8192},(_,i)=>[i/8192,.5+Math.sin(i/15)*.01,.5]));
  const g=strokeGeometry(s,1400);
  assert.ok(g.path && !/NaN|Infinity/.test(g.path));
  assert.ok(g.center.length<=s.points.length*256);
});
console.log(`ink geometry: ${checks} checks passed`);
