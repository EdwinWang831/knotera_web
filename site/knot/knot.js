// knotera.cn, shot 4: a rope of three strands (教材 · 课件 · 习题) ties itself into a knot, is pulled tight and
// lights up, then loosens as it is forgotten and slips open again.
//
// The rope is a chain of points that follow a target path through damped springs, so it has weight and a little
// rebound; the target is an overhand knot (an opened trefoil) whose size is the knot's tightness, between two
// tails that share a fixed length of rope: a bigger knot eats rope and pulls the ends in. The three strands are
// twisted around the centre line with parallel-transport frames; a dark sleeve one size up leaves a hairline gap
// where the rope crosses itself, as the knot in the mark does.
import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';

const INK = 0x15110c, AMBER = 0xf2b54e;
const STRANDS = [{name: '教材', color: 0xd29a3c}, {name: '课件', color: 0x5f9c88}, {name: '习题', color: 0xb9504a}];
const N = 260;            // points along the rope
const RADIAL = 10;        // sides of each strand
const LENGTH = 22;        // rope length
const R = 0.19;           // rope radius
const TWIST = 2.2;        // turns of the strands per unit of rope

const ease = t => t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const mix = (a, b, t) => a + (b - a) * t;

// ---------- the path the rope wants to lie on ----------
// An overhand knot: a trefoil cut open at its lowest lobe. `size` is its scale (big = loose loops, small = pulled
// tight); `tie` blends from a straight rope to the knot; `sag` lets the loops hang as the hold is lost.
const KNOT = 300;
function knotPoints(size, sag) {
  const pts = [], a = Math.PI + .5, b = 3 * Math.PI - .5;
  for (let i = 0; i <= KNOT; i++) {
    const t = mix(a, b, i / KNOT);
    const x = Math.sin(t) + 2 * Math.sin(2 * t), y = Math.cos(t) - 2 * Math.cos(2 * t), z = -Math.sin(3 * t);
    const p = new THREE.Vector3(x * size, (y + 3) * size, z * size * 1.1);
    p.y -= sag * size * (1 - Math.abs(i / KNOT - .5) * 2) * 1.4 * Math.max(0, p.y / (5 * size));   // loops droop
    pts.push(p);
  }
  return pts;
}
const arc = pts => { let s = 0; for (let i = 1; i < pts.length; i++) s += pts[i].distanceTo(pts[i - 1]); return s; };

// Resample a polyline to n points spaced evenly along it.
function resample(pts, n) {
  const d = [0]; for (let i = 1; i < pts.length; i++) d.push(d[i - 1] + pts[i].distanceTo(pts[i - 1]));
  const out = [], total = d[d.length - 1]; let j = 1;
  for (let i = 0; i < n; i++) {
    const s = total * i / (n - 1); while (j < d.length - 1 && d[j] < s) j++;
    const f = (s - d[j - 1]) / Math.max(1e-6, d[j] - d[j - 1]);
    out.push(new THREE.Vector3().lerpVectors(pts[j - 1], pts[j], clamp(f)));
  }
  return out;
}

function targetPath(state, time) {
  const {tie, size, sag} = state;
  const k = knotPoints(size, sag), used = arc(k);
  // the tails share what rope the knot leaves; they leave the knot sideways, then run level
  const tail = Math.max(1, (LENGTH - used) / 2), start = k[0], end = k[k.length - 1];
  const left = [], right = [];
  for (let i = 12; i >= 1; i--) left.push(new THREE.Vector3(start.x - tail * i / 12, start.y * (1 - i / 12) ** 2, 0));
  for (let i = 1; i <= 12; i++) right.push(new THREE.Vector3(end.x + tail * i / 12, end.y * (1 - i / 12) ** 2, 0));
  const knotted = resample([...left, ...k, ...right], N);
  // straight: the same rope laid along x, with a slow wave as if in water
  const straight = [];
  for (let i = 0; i < N; i++) {
    const x = (i / (N - 1) - .5) * LENGTH * .92;
    straight.push(new THREE.Vector3(x, Math.sin(x * .7 + time * 1.3) * .18, Math.cos(x * .5 + time) * .25));
  }
  // tying runs from the middle out: the knot's middle forms first, the tails last
  return knotted.map((p, i) => {
    const w = 1 - Math.abs(i / (N - 1) - .5) * 2, local = ease(clamp(tie * 1.6 - (1 - w) * .6));
    return new THREE.Vector3().lerpVectors(straight[i], p, local);
  });
}

// ---------- the timeline: tied, pulled tight, held, forgotten, slipped open ----------
const PHASES = [
  [1.6, 'still'], [3.2, 'tie'], [1.4, 'pull'], [2.4, 'hold'], [3.6, 'loosen'], [1.6, 'slip'],
];
const LOOP = PHASES.reduce((s, [d]) => s + d, 0);
function stateAt(t) {
  let at = t % LOOP, phase = PHASES[0][1], f = 0;
  for (const [d, name] of PHASES) { if (at <= d) { phase = name; f = at / d; break; } at -= d; }
  const LOOSE = .62, TIGHT = .4, SLACK = .78;
  switch (phase) {
    case 'still': return {tie: 0, size: LOOSE, sag: 0, glow: 0, phase};
    case 'tie': return {tie: ease(f), size: LOOSE, sag: 0, glow: 0, phase};
    case 'pull': return {tie: 1, size: mix(LOOSE, TIGHT, ease(f)), sag: 0, glow: ease(clamp(f * 1.3 - .3)), phase};
    case 'hold': return {tie: 1, size: TIGHT, sag: 0, glow: .85 + .15 * Math.cos(f * Math.PI * 2), phase};
    case 'loosen': return {tie: mix(1, .82, ease(f)), size: mix(TIGHT, SLACK, ease(f)), sag: ease(f), glow: 1 - ease(clamp(f * 1.4)), phase};
    default: return {tie: mix(.82, 0, ease(f)), size: SLACK, sag: 1 - f, glow: 0, phase};
  }
}
// The hold (把握) as a dial, 0–1, when the reader drags it instead of watching the loop.
const stateOfHold = h => ({tie: 1, size: mix(.78, .4, h), sag: 1 - h, glow: Math.pow(h, 1.6), phase: 'hold'});

// ---------- scene ----------
export function mount(canvas, {onPhase} = {}) {
  const renderer = new THREE.WebGLRenderer({canvas, antialias: true, powerPreference: 'high-performance'});
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.05;
  const scene = new THREE.Scene(); scene.background = new THREE.Color(INK); scene.fog = new THREE.Fog(INK, 14, 30);
  const camera = new THREE.PerspectiveCamera(32, 1, .1, 100); camera.position.set(0, 1.4, 15);
  scene.add(new THREE.HemisphereLight(0xfff1dc, 0x1a1208, .7));
  const key = new THREE.DirectionalLight(0xfff0d8, 2.2); key.position.set(4, 6, 8); scene.add(key);
  const rim = new THREE.DirectionalLight(AMBER, 1.4); rim.position.set(-6, 2, -6); scene.add(rim);
  const core = new THREE.PointLight(AMBER, 0, 7, 2); scene.add(core);
  // dust in the air, a little depth
  const dust = new THREE.BufferGeometry(), dp = new Float32Array(600 * 3);
  for (let i = 0; i < dp.length; i++) dp[i] = (Math.random() - .5) * [26, 14, 14][i % 3];
  dust.setAttribute('position', new THREE.BufferAttribute(dp, 3));
  const motes = new THREE.Points(dust, new THREE.PointsMaterial({color: 0xcdb48a, size: .03, transparent: true, opacity: .35, depthWrite: false}));
  scene.add(motes);

  // tube meshes updated in place every frame
  const tube = (radius, material) => {
    const g = new THREE.BufferGeometry(), pos = new Float32Array(N * RADIAL * 3), nor = new Float32Array(N * RADIAL * 3), idx = [];
    for (let i = 0; i < N - 1; i++) for (let j = 0; j < RADIAL; j++) {
      const a = i * RADIAL + j, b = i * RADIAL + (j + 1) % RADIAL, c = a + RADIAL, d = b + RADIAL; idx.push(a, b, c, b, d, c);
    }
    g.setIndex(idx); g.setAttribute('position', new THREE.BufferAttribute(pos, 3)); g.setAttribute('normal', new THREE.BufferAttribute(nor, 3));
    const m = new THREE.Mesh(g, material); m.frustumCulled = false; scene.add(m);
    return {g, pos, nor, radius, mesh: m};
  };
  const strands = STRANDS.map(s => tube(R * .56, new THREE.MeshStandardMaterial({color: s.color, roughness: .62, metalness: .05, emissive: AMBER, emissiveIntensity: 0})));
  const sleeve = tube(R * 1.32, new THREE.MeshBasicMaterial({color: INK, side: THREE.BackSide}));

  const composer = new EffectComposer(renderer);
  composer.addPass(new RenderPass(scene, camera));
  const bloom = new UnrealBloomPass(new THREE.Vector2(1, 1), .5, .5, .72); composer.addPass(bloom);
  composer.addPass(new OutputPass());

  // the rope: points that chase the target through damped springs
  const P = targetPath(stateAt(0), 0), V = P.map(() => new THREE.Vector3());
  const T = [], NO = [], BI = [];
  for (let i = 0; i < N; i++) { T.push(new THREE.Vector3()); NO.push(new THREE.Vector3()); BI.push(new THREE.Vector3()); }

  function frames() {
    // tangents, then normals carried along without twisting (parallel transport)
    for (let i = 0; i < N; i++) T[i].subVectors(P[Math.min(N - 1, i + 1)], P[Math.max(0, i - 1)]).normalize();
    const up = Math.abs(T[0].y) < .9 ? new THREE.Vector3(0, 1, 0) : new THREE.Vector3(1, 0, 0);
    NO[0].crossVectors(T[0], up).normalize(); BI[0].crossVectors(T[0], NO[0]);
    const axis = new THREE.Vector3(), q = new THREE.Quaternion();
    for (let i = 1; i < N; i++) {
      axis.crossVectors(T[i - 1], T[i]); const s = axis.length();
      NO[i].copy(NO[i - 1]);
      if (s > 1e-6) { q.setFromAxisAngle(axis.divideScalar(s), Math.asin(clamp(s, -1, 1))); NO[i].applyQuaternion(q); }
      BI[i].crossVectors(T[i], NO[i]);
    }
  }
  const off = new THREE.Vector3(), rad = new THREE.Vector3();
  function build(t, centreOffset, phaseOffset) {
    let s = 0;
    for (let i = 0; i < N; i++) {
      if (i) s += P[i].distanceTo(P[i - 1]);
      const th = phaseOffset + s * TWIST;
      off.copy(NO[i]).multiplyScalar(Math.cos(th) * centreOffset).addScaledVector(BI[i], Math.sin(th) * centreOffset);
      for (let j = 0; j < RADIAL; j++) {
        const a = j / RADIAL * Math.PI * 2;
        rad.copy(NO[i]).multiplyScalar(Math.cos(a)).addScaledVector(BI[i], Math.sin(a));
        const k = (i * RADIAL + j) * 3;
        t.pos[k] = P[i].x + off.x + rad.x * t.radius; t.pos[k + 1] = P[i].y + off.y + rad.y * t.radius; t.pos[k + 2] = P[i].z + off.z + rad.z * t.radius;
        t.nor[k] = rad.x; t.nor[k + 1] = rad.y; t.nor[k + 2] = rad.z;
      }
    }
    t.g.attributes.position.needsUpdate = true; t.g.attributes.normal.needsUpdate = true;
  }

  let clock = 0, last = performance.now(), playing = true, manual = null, lastPhase = '', raf = 0;
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  function step(dt) {
    const st = manual !== null ? stateOfHold(manual) : stateAt(clock);
    if (st.phase !== lastPhase) { lastPhase = st.phase; onPhase && onPhase(st.phase); }
    const target = targetPath(st, clock);
    // stiffer in the middle, so the tails trail; underdamped, so a pull overshoots a little
    const sub = 3, h = dt / sub;
    for (let k = 0; k < sub; k++) for (let i = 0; i < N; i++) {
      const w = 1 - Math.abs(i / (N - 1) - .5) * 2, kk = 34 + 40 * w, c = 7.5;
      V[i].x += (kk * (target[i].x - P[i].x) - c * V[i].x) * h;
      V[i].y += (kk * (target[i].y - P[i].y) - c * V[i].y - 1.2 * st.sag) * h;
      V[i].z += (kk * (target[i].z - P[i].z) - c * V[i].z) * h;
      P[i].addScaledVector(V[i], h);
    }
    frames();
    strands.forEach((t, k) => build(t, R * .52, k / 3 * Math.PI * 2));
    build(sleeve, 0, 0);
    // the light in the knot is the hold
    strands.forEach(t => t.mesh.material.emissiveIntensity = st.glow * .32);
    core.intensity = st.glow * 7; core.position.set(0, st.size * 2.6, 1.2);
    bloom.strength = .35 + st.glow * .55;
    motes.rotation.y += dt * .02;
    camera.position.x = Math.sin(clock * .12) * 1.6; camera.lookAt(0, 1.5, 0);
  }
  function frame(now) {
    const dt = Math.min(.05, (now - last) / 1000); last = now;
    if (playing) clock += dt;
    step(dt);
    composer.render();
    raf = requestAnimationFrame(frame);
  }
  function resize() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    renderer.setSize(w, h, false); composer.setSize(w, h); bloom.resolution.set(w, h);
    camera.aspect = w / h; camera.position.z = w / h < 1 ? 24 : 15; camera.updateProjectionMatrix();
  }
  addEventListener('resize', resize); resize();
  if (reduce) { manual = 1; playing = false; }
  raf = requestAnimationFrame(frame);
  return {
    play(on) { playing = on; if (on) manual = null; },
    hold(h) { manual = h; },
    seek(t) { clock = t; },
    // Stop at time t, as the rope would be had it run the three seconds before: for stills and for recording.
    settle(t) {
      playing = false; manual = null; clock = Math.max(0, t - 3);
      while (clock < t) { clock += 1 / 60; step(1 / 60); }
      composer.render();
    },
    loop: LOOP,
    points: () => P,
    strands: STRANDS,
    stop() { cancelAnimationFrame(raf); renderer.dispose(); },
  };
}
