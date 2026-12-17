// knotera.cn, first screen: a few hundred thin paper cards (pages, with faint lines of text, a few marked in a reader's
// colours) float in light. The cursor pushes and spins them like a hand through water; a click threads them on one
// string through their middles and ties it into a knot, like pages bound along a cord; another click lets them go.
//
// Each card is pulled by a spring towards a home: in the cloud its home drifts and it turns slowly; in the knot its
// home is a place along a (2,3) torus knot, taken in the order the cards lay from left to right so the string does not
// snag, and it turns to face along the string. Cards keep apart (a uniform grid keeps that cheap) and are pushed and
// spun by the cursor, more the faster it moves. Lit by a room environment; one soft shadow falls on the floor.
import * as THREE from 'three';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';

const PAPER = 0xefebe4;
const N = 180;
const CENTRE = new THREE.Vector3(3.1, .2, 0);
const W = .62, H = .82, D = .028, RADIUS = .06;          // a card: a small page, a little thick, rounded corners
// what is printed on a card: plain lines of text, or a line marked in one of the four colours (重点 疑问 懂了 联系)
const KINDS = [{mark: null, share: .76}, {mark: '#e2b043', share: .06}, {mark: '#d7646b', share: .06}, {mark: '#5fa58b', share: .06}, {mark: '#a38bca', share: .06}];

const rand = (a, b) => a + Math.random() * (b - a);

function knotPoint(t, out) {
  const p = 2, q = 3, r = 2.1 + .85 * Math.cos(q * t), k = 1.12;
  return out.set(r * Math.cos(p * t) * k, (.85 * Math.sin(q * t) + .1) * k * 1.25, r * Math.sin(p * t) * .55 * k);
}

function cardGeometry() {
  const s = new THREE.Shape(), w = W / 2 - RADIUS, h = H / 2 - RADIUS;
  s.moveTo(-w, -H / 2); s.lineTo(w, -H / 2); s.quadraticCurveTo(W / 2, -H / 2, W / 2, -h); s.lineTo(W / 2, h);
  s.quadraticCurveTo(W / 2, H / 2, w, H / 2); s.lineTo(-w, H / 2); s.quadraticCurveTo(-W / 2, H / 2, -W / 2, h);
  s.lineTo(-W / 2, -h); s.quadraticCurveTo(-W / 2, -H / 2, -w, -H / 2);
  const g = new THREE.ExtrudeGeometry(s, {depth: D, bevelEnabled: true, bevelThickness: .006, bevelSize: .006, bevelSegments: 2, curveSegments: 6});
  g.translate(0, 0, -D / 2);
  // map the face to the card's texture
  const uv = g.attributes.uv, pos = g.attributes.position;
  for (let i = 0; i < uv.count; i++) uv.setXY(i, pos.getX(i) / W + .5, pos.getY(i) / H + .5);
  return g;
}

function pageTexture(mark, seed) {
  const c = document.createElement('canvas'); c.width = 248; c.height = 328;
  const x = c.getContext('2d'); x.fillStyle = '#f7f3ec'; x.fillRect(0, 0, c.width, c.height);
  let r = seed; const rnd = () => (r = (r * 9301 + 49297) % 233280) / 233280;
  const lines = 13, top = 34, gap = 20;
  const marked = mark ? 3 + Math.floor(rnd() * 7) : -1;
  for (let i = 0; i < lines; i++) {
    const y = top + i * gap, len = i % 5 === 4 ? .45 + rnd() * .3 : .78 + rnd() * .14;
    if (i === marked) { x.fillStyle = mark; x.globalAlpha = .8; x.fillRect(22, y - 7, (c.width - 44) * len, 13); x.globalAlpha = 1; }
    x.fillStyle = '#b9b0a4'; x.fillRect(26, y - 2, (c.width - 52) * len, 4);
  }
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 4;
  return t;
}

export function mount(canvas, {onState} = {}) {
  const renderer = new THREE.WebGLRenderer({canvas, antialias: true});
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.0;
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.VSMShadowMap;
  const scene = new THREE.Scene(); scene.background = new THREE.Color(PAPER);
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), .04).texture;
  const camera = new THREE.PerspectiveCamera(30, 1, .1, 100); camera.position.set(0, .6, 15.5);
  // soft fill from the sky and from where we stand, so a card's back is paper in shade, not black
  scene.add(new THREE.HemisphereLight(0xffffff, 0xdcd3c6, 1.1));
  const fill = new THREE.DirectionalLight(0xfff6ea, .9); fill.position.set(-2, 1, 12); scene.add(fill);
  const sun = new THREE.DirectionalLight(0xffffff, 1.5); sun.position.set(3, 9, 6); sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024); sun.shadow.radius = 14; sun.shadow.blurSamples = 16; sun.shadow.bias = -.0008; sun.shadow.normalBias = .03;
  Object.assign(sun.shadow.camera, {left: -10, right: 10, top: 10, bottom: -10, near: 1, far: 30}); scene.add(sun);
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(60, 60), new THREE.ShadowMaterial({opacity: .09}));
  floor.rotation.x = -Math.PI / 2; floor.position.y = -3.6; floor.receiveShadow = true; scene.add(floor);

  // cards: one instanced mesh per kind of print, so each kind carries its own texture
  const geo = cardGeometry();
  const C = [], meshes = [];
  KINDS.forEach((k, kind) => {
    const count = Math.round(N * k.share);
    const mat = new THREE.MeshPhysicalMaterial({map: pageTexture(k.mark, 17 + kind * 31), roughness: .62, sheen: .4, sheenRoughness: .8, clearcoat: .15});
    const mesh = new THREE.InstancedMesh(geo, mat, count); mesh.castShadow = true; scene.add(mesh); meshes.push(mesh);
    for (let i = 0; i < count; i++) {
      const home = new THREE.Vector3(rand(-1, 1), rand(-1, 1), rand(-1, 1)).normalize().multiplyScalar(Math.cbrt(Math.random()) * 3.1);
      home.z *= .8; home.add(CENTRE);
      const turn = new THREE.Quaternion().setFromEuler(new THREE.Euler(rand(-1.2, 1.2), rand(-1.4, 1.4), rand(-.9, .9)));
      C.push({mesh, index: i, home, turn, seed: rand(0, 100), s: rand(.92, 1.08), p: home.clone().add(new THREE.Vector3(rand(-.4, .4), rand(-.4, .4), rand(-.4, .4))), v: new THREE.Vector3(),
              q: turn.clone(), w: new THREE.Vector3(), slot: 0});
    }
  });
  const order = C.map((c, i) => i).sort((a, b) => C[a].home.x - C[b].home.x || C[a].home.y - C[b].home.y);
  order.forEach((i, k) => C[i].slot = k / C.length * Math.PI * 2);

  // the string through the cards' middles, shown while they are tied
  const threadMat = new THREE.MeshStandardMaterial({color: 0x2b2420, roughness: .5, transparent: true, opacity: 0});
  let thread = null;
  function rebuildThread() {
    const pts = order.map(i => C[i].p.clone()); pts.push(pts[0].clone());
    const g = new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts, true), C.length * 3, .018, 6, true);
    if (thread) { thread.geometry.dispose(); thread.geometry = g; } else { thread = new THREE.Mesh(g, threadMat); thread.castShadow = true; scene.add(thread); }
  }

  const ray = new THREE.Raycaster(), ndc = new THREE.Vector2(9, 9), plane = new THREE.Plane(new THREE.Vector3(0, 0, 1), 0);
  const cursor = new THREE.Vector3(99, 99, 0), lastCursor = new THREE.Vector3(99, 99, 0), cursorV = new THREE.Vector3();
  let inside = false;
  canvas.addEventListener('pointermove', e => { const r = canvas.getBoundingClientRect(); ndc.set((e.clientX - r.left) / r.width * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1); inside = true; });
  canvas.addEventListener('pointerleave', () => { inside = false; });

  let tied = 0, tieTarget = 0, clock = 0, last = performance.now(), raf = 0, frozen = false;
  const setTied = on => { tieTarget = on ? 1 : 0; onState && onState(on ? 'tied' : 'loose'); };
  canvas.addEventListener('click', () => setTied(!tieTarget));

  const CELL = .8, grid = new Map(), REACH = .36;
  const key = (x, y, z) => ((Math.floor(x / CELL) * 73856093) ^ (Math.floor(y / CELL) * 19349663) ^ (Math.floor(z / CELL) * 83492791));
  const a1 = new THREE.Vector3(), a2 = new THREE.Vector3(), a3 = new THREE.Vector3(), M = new THREE.Matrix4(), S = new THREE.Vector3();
  const qT = new THREE.Quaternion(), qS = new THREE.Quaternion(), qD = new THREE.Quaternion(), basis = new THREE.Matrix4(), Z = new THREE.Vector3(0, 0, 1);

  function step(dt) {
    clock += dt;
    tied += (tieTarget - tied) * Math.min(1, dt * 2.0);
    if (inside) { ray.setFromCamera(ndc, camera); ray.ray.intersectPlane(plane, cursor); } else cursor.set(99, 99, 0);
    cursorV.subVectors(cursor, lastCursor).divideScalar(Math.max(dt, 1e-3)); if (cursorV.length() > 40) cursorV.set(0, 0, 0);
    lastCursor.copy(cursor);
    const spin = clock * .1, cs = Math.cos(spin), sn = Math.sin(spin);
    for (const c of C) {
      // where it wants to be
      const drift = a1.set(Math.sin(clock * .4 + c.seed) * .16, Math.cos(clock * .33 + c.seed * 1.3) * .2, Math.sin(clock * .27 + c.seed * .7) * .16).add(c.home);
      const k = knotPoint(c.slot, a2), kn = knotPoint(c.slot + .01, a3);
      let x = k.x * cs + k.z * sn, z = -k.x * sn + k.z * cs; k.x = x; k.z = z;
      x = kn.x * cs + kn.z * sn; z = -kn.x * sn + kn.z * cs; kn.x = x; kn.z = z;
      const tangent = kn.sub(k).normalize();
      k.add(CENTRE);
      const target = drift.lerp(k, tied);
      c.v.addScaledVector(a3.subVectors(target, c.p), (3 + 10 * tied) * dt);
      // how it wants to turn: tumbling slowly in the cloud, facing along the string in the knot
      qT.copy(c.turn).multiply(qS.setFromAxisAngle(a3.set(Math.sin(c.seed), Math.cos(c.seed), .3).normalize(), clock * .25 + c.seed));
      if (tied > .001) {
        const up = a3.set(0, 1, 0); const side = new THREE.Vector3().crossVectors(up, tangent).normalize(); up.crossVectors(tangent, side);
        basis.makeBasis(side, up, tangent); qD.setFromRotationMatrix(basis); qT.slerp(qD, tied);
      }
      c.q.slerp(qT, 1 - Math.exp(-dt * (1.6 + 5 * tied)));
      // the cursor pushes and spins cards near it
      const d = a3.subVectors(c.p, cursor); d.z *= .5; const dist = d.length(), reach = 1.3 + Math.min(cursorV.length(), 14) * .05;
      if (dist < reach) {
        const f = (1 - dist / reach) ** 2, speed = cursorV.length();
        c.v.addScaledVector(d.normalize(), f * (9 + speed * 1.6) * dt * 3).addScaledVector(cursorV, f * .9 * dt * 3);
        c.w.add(a1.crossVectors(Z, cursorV).multiplyScalar(f * .35 * dt * 3));
      }
      if (c.w.lengthSq() > 1e-6) { const ang = c.w.length() * dt; c.q.premultiply(qS.setFromAxisAngle(a1.copy(c.w).normalize(), ang)); }
      c.w.multiplyScalar(Math.exp(-dt * 1.8));
      c.v.multiplyScalar(Math.exp(-dt * (2.6 + 2 * tied)));
    }
    // cards keep apart (as spheres a little smaller than the card; in the knot they may stack close, as pages do)
    const reach = REACH * (1 - .62 * tied);
    grid.clear();
    C.forEach((c, i) => { const k = key(c.p.x, c.p.y, c.p.z); (grid.get(k) || grid.set(k, []).get(k)).push(i); });
    for (let i = 0; i < C.length; i++) {
      const a = C[i];
      for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) for (let dz = -1; dz <= 1; dz++) {
        const list = grid.get(key(a.p.x + dx * CELL, a.p.y + dy * CELL, a.p.z + dz * CELL)); if (!list) continue;
        for (const j of list) {
          if (j <= i) continue; const b = C[j], dd = a1.subVectors(a.p, b.p), l = dd.length(), min = reach * 2;
          if (l > 0 && l < min) { const push = (min - l) / 2; dd.multiplyScalar(1 / l); a.p.addScaledVector(dd, push); b.p.addScaledVector(dd, -push); }
        }
      }
    }
    for (const c of C) { c.p.addScaledVector(c.v, dt); M.compose(c.p, c.q, S.setScalar(c.s)); c.mesh.setMatrixAt(c.index, M); }
    meshes.forEach(m => m.instanceMatrix.needsUpdate = true);
    threadMat.opacity = Math.max(0, tied * 1.4 - .4);
    if (threadMat.opacity > .01) { rebuildThread(); thread.visible = true; } else if (thread) thread.visible = false;
    camera.position.x = Math.sin(clock * .1) * .6; camera.lookAt(1.1, .1, 0);
  }
  function frame(now) {
    const dt = Math.min(.033, (now - last) / 1000); last = now;
    if (!frozen) step(dt);
    renderer.render(scene, camera);
    raf = requestAnimationFrame(frame);
  }
  function resize() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    renderer.setSize(w, h, false); camera.aspect = w / h; camera.position.z = w / h < 1 ? 26 : 15.5; camera.updateProjectionMatrix();
  }
  addEventListener('resize', resize); resize();
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) { tieTarget = tied = 1; for (let i = 0; i < 400; i++) step(1 / 60); frozen = true; }
  raf = requestAnimationFrame(frame);
  return {
    tie: setTied,
    // run the simulation for `seconds` at 60 Hz without waiting for frames, then hold: for stills
    settle(seconds, {tie, cursor: at} = {}) {
      frozen = true; if (tie !== undefined) tieTarget = tie ? 1 : 0;
      for (let i = 0; i < seconds * 60; i++) {
        if (at) { const t = i / (seconds * 60); ndc.set(at[0] + (at[2] - at[0]) * t, at[1] + (at[3] - at[1]) * t); inside = true; }
        step(1 / 60);
      }
      inside = false; renderer.render(scene, camera);
    },
    resume() { frozen = false; last = performance.now(); },
    stop() { cancelAnimationFrame(raf); renderer.dispose(); },
  };
}
