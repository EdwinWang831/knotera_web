// knotera.cn, first screen, step one: the scene and how it feels in the hand.
// An iPad stands in the light showing knotera's two-page reader; beside it, on the same table, lies the reader's
// knowledge map: a pin board, one line of pins per concept (结) running back from the front edge where it is named,
// each pin's height how well that part is known, pink hollows where the reader is stuck. Everything shares one light and one floor, so the device and the map are one scene.
//
// Feel: the camera drifts with the cursor; the iPad turns a little towards it and can be dragged round, springing back
// when let go; pins rise under the cursor (the row's concept is named) and a press sends a ring across the map. Things
// arrive on springs: the iPad rises into place, the map grows from the middle out.
import * as THREE from 'three';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { SCREEN, drawReader } from './reader.js';

const PAPER = 0xefebe4, PIN = new THREE.Color(0xf8f5ef), AMBER = new THREE.Color(0xe2a73a), PINK = new THREE.Color(0xd7646b);
export const ROWS_NAMED = ['上极限', '下极限', '子列', '部分和', '级数收敛', '柯西准则', '比较判别法', '比值判别法', '根值判别法', '绝对收敛',
  '条件收敛', '一致收敛', '逐项求导', '逐项积分', '幂级数', '收敛半径', '泰勒展开', '傅里叶级数', '一致连续', '含参积分'];
const LABELLED = new Set(['上极限', '部分和', '比值判别法', '一致收敛', '幂级数', '傅里叶级数']);
// concepts run left to right; DEPTH pins of each run back from the front edge
const CONCEPTS = ROWS_NAMED.length, DEPTH = 12, SP = .24, RISE = .6, LEN = .5, RAD = .058, TOP = .62;
// how well this reader knows each concept (上极限 and 一致收敛 have hollows where they are stuck)
const KNOWN = [.55, .72, .5, .86, .8, .6, .74, .55, .42, .7, .5, .58, .62, .5, .82, .66, .9, .4, .56, .3];

const smooth = (a, b, x) => { const t = Math.min(1, Math.max(0, (x - a) / (b - a))); return t * t * (3 - 2 * t); };
const gauss = (d, s) => Math.exp(-(d * d) / (2 * s * s));

function roundedRect(w, h, r) {
  const s = new THREE.Shape(), x = -w / 2, y = -h / 2;
  s.moveTo(x + r, y); s.lineTo(x + w - r, y); s.quadraticCurveTo(x + w, y, x + w, y + r); s.lineTo(x + w, y + h - r);
  s.quadraticCurveTo(x + w, y + h, x + w - r, y + h); s.lineTo(x + r, y + h); s.quadraticCurveTo(x, y + h, x, y + h - r);
  s.lineTo(x, y + r); s.quadraticCurveTo(x, y, x + r, y);
  const g = new THREE.ShapeGeometry(s, 12), uv = g.attributes.uv, p = g.attributes.position;
  for (let i = 0; i < uv.count; i++) uv.setXY(i, p.getX(i) / w + .5, p.getY(i) / h + .5);
  return g;
}

export function mount(canvas, {labelLayer, onRow} = {}) {
  const narrow = () => canvas.clientWidth / Math.max(1, canvas.clientHeight) < .9;
  const renderer = new THREE.WebGLRenderer({canvas, antialias: true});
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.0;
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.VSMShadowMap;
  const scene = new THREE.Scene(); scene.background = new THREE.Color(PAPER);
  scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), .04).texture;
  scene.add(new THREE.HemisphereLight(0xffffff, 0xd9d0c2, .5));
  const sun = new THREE.DirectionalLight(0xfff4e6, 2.0); sun.position.set(-5, 10, 7); sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048); sun.shadow.radius = 8; sun.shadow.blurSamples = 12; sun.shadow.bias = -.0006; sun.shadow.normalBias = .02;
  Object.assign(sun.shadow.camera, {left: -9, right: 9, top: 9, bottom: -9, near: 1, far: 30}); scene.add(sun);
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(80, 80), new THREE.ShadowMaterial({opacity: .11}));
  floor.rotation.x = -Math.PI / 2; floor.receiveShadow = true; scene.add(floor);
  const camera = new THREE.PerspectiveCamera(30, 1, .1, 100);

  // ---------- the iPad ----------
  const ipad = new THREE.Group(), turn = new THREE.Group(); ipad.add(turn); scene.add(ipad);
  const body = new THREE.Mesh(new RoundedBoxGeometry(6.2, 4.47, .16, 6, .3),
    new THREE.MeshPhysicalMaterial({color: 0xd6d7da, metalness: .85, roughness: .3, clearcoat: .3}));
  body.castShadow = true; turn.add(body);
  const glass = new THREE.Mesh(roundedRect(6.02, 4.29, .22), new THREE.MeshPhysicalMaterial({color: 0x0d0d0f, roughness: .12, clearcoat: 1, clearcoatRoughness: .05}));
  glass.position.z = .081; turn.add(glass);
  const screenCanvas = document.createElement('canvas'); screenCanvas.width = SCREEN.w; screenCanvas.height = SCREEN.h;
  const screenTex = new THREE.CanvasTexture(screenCanvas); screenTex.colorSpace = THREE.SRGBColorSpace;
  screenTex.anisotropy = renderer.capabilities.getMaxAnisotropy();
  const screen = new THREE.Mesh(roundedRect(5.78, 4.05, .14),
    new THREE.MeshPhysicalMaterial({color: 0x000000, emissive: 0xffffff, emissiveMap: screenTex, emissiveIntensity: 1, roughness: .14, clearcoat: 1, clearcoatRoughness: .04}));
  screen.material.toneMapped = false; screen.position.z = .083; turn.add(screen);
  const ctx = screenCanvas.getContext('2d');
  drawReader(ctx, null); screenTex.needsUpdate = true;
  const page = new Image(); page.onload = () => { drawReader(ctx, page); screenTex.needsUpdate = true; dirty = true; };
  page.src = new URL('./assets/page-1.jpg', import.meta.url).href;

  // ---------- the knowledge map ----------
  const N = CONCEPTS * DEPTH, MW = CONCEPTS * SP, MD = DEPTH * SP;
  const slab = new THREE.Mesh(new RoundedBoxGeometry(MW + .4, TOP, MD + .4, 4, .06), new THREE.MeshStandardMaterial({color: 0xe5dfd4, roughness: .85}));
  slab.receiveShadow = true; slab.castShadow = true;
  const map = new THREE.Group(); map.add(slab); slab.position.y = TOP / 2; scene.add(map);
  const pins = new THREE.InstancedMesh(new THREE.CapsuleGeometry(RAD, LEN, 3, 12), new THREE.MeshPhysicalMaterial({roughness: .28, clearcoat: .8, clearcoatRoughness: .15}), N);
  pins.castShadow = true; pins.receiveShadow = true; map.add(pins);
  const X = new Float32Array(N), Z = new Float32Array(N), ROW = new Int16Array(N), SHAPE = new Float32Array(N), STUCK = new Float32Array(N), DIST = new Float32Array(N);
  const h = new Float32Array(N), v = new Float32Array(N), trace = new Float32Array(N), mark = new Float32Array(N);
  for (let c = 0, i = 0; c < CONCEPTS; c++) for (let d = 0; d < DEPTH; d++, i++) {
    // concept c runs back from the front edge (d = 0 nearest)
    X[i] = (c - (CONCEPTS - 1) / 2) * SP; Z[i] = ((DEPTH - 1) / 2 - d) * SP; ROW[i] = c; DIST[i] = Math.hypot(X[i], Z[i]);
    const near = c > 0 ? KNOWN[c - 1] : KNOWN[c], far = c < CONCEPTS - 1 ? KNOWN[c + 1] : KNOWN[c];
    SHAPE[i] = Math.min(1, (KNOWN[c] * .7 + (near + far) * .15) * (.82 + .18 * Math.sin(d * .7 + c * 1.3)));
    // stuck: part of 上极限 (the ε characterisation) and a little of 一致收敛
    STUCK[i] = c === 0 ? gauss(d - 5, 2.4) : c === 11 ? .7 * gauss(d - 7, 1.6) : 0;
  }
  const rings = [];

  // ---------- labels for some rows, kept beside the map's left edge ----------
  const labels = [];
  if (labelLayer) ROWS_NAMED.forEach((name, c) => {
    if (!LABELLED.has(name)) return;
    const el = document.createElement('div'); el.className = 'row-label' + (STUCK[c * DEPTH + 5] > .5 ? ' stuck' : ''); el.textContent = name; labelLayer.appendChild(el);
    labels.push({el, c});
  });

  // ---------- the cursor ----------
  const ray = new THREE.Raycaster(), ndc = new THREE.Vector2(), mouse = new THREE.Vector2(), mapTop = new THREE.Plane(new THREE.Vector3(0, 1, 0), -(TOP + .3));
  const hit = new THREE.Vector3(); let pointer = false, moved = 0, drag = null;
  const spin = {x: 0, y: 0, vx: 0, vy: 0};
  const setNdc = e => { const b = canvas.getBoundingClientRect(); ndc.set((e.clientX - b.left) / b.width * 2 - 1, -((e.clientY - b.top) / b.height) * 2 + 1); };
  canvas.addEventListener('pointermove', e => {
    setNdc(e); pointer = true; moved = .25;
    if (drag) { spin.y = drag.y + (e.clientX - drag.cx) * .006; spin.x = Math.max(-.5, Math.min(.5, drag.x + (e.clientY - drag.cy) * .004)); }
    else canvas.style.cursor = overIpad() ? 'grab' : overMap() ? 'crosshair' : 'default';
  });
  canvas.addEventListener('pointerleave', () => { pointer = false; onRow && onRow(null); });
  canvas.addEventListener('pointerdown', e => {
    setNdc(e);
    if (overIpad()) { drag = {cx: e.clientX, cy: e.clientY, x: spin.x, y: spin.y}; canvas.setPointerCapture(e.pointerId); canvas.style.cursor = 'grabbing'; }
    else if (overMap()) press();
  });
  canvas.addEventListener('pointerup', () => { drag = null; });
  function overIpad() { ray.setFromCamera(ndc, camera); return ray.intersectObject(body, false).length > 0 || ray.intersectObject(screen, false).length > 0; }
  function overMap() {
    ray.setFromCamera(ndc, camera); if (!ray.ray.intersectPlane(mapTop, hit)) return false;
    map.worldToLocal(hit); return Math.abs(hit.x) < MW / 2 + .1 && Math.abs(hit.z) < MD / 2 + .1;
  }
  function press() { rings.push({x: hit.x, z: hit.z, t: 0}); for (let i = 0; i < N; i++) mark[i] = Math.min(.4, mark[i] + .25 * gauss(Math.hypot(X[i] - hit.x, Z[i] - hit.z), .55)); }

  // ---------- each frame ----------
  let clock = 0, last = performance.now(), raf = 0, frozen = false, dirty = true;
  const ipadY = {p: -3.2, v: 0}, cam = new THREE.Vector3(), M = new THREE.Matrix4(), P = new THREE.Vector3(), Q = new THREE.Quaternion(), S = new THREE.Vector3(1, 1, 1);
  const col = new THREE.Color(), anchor = new THREE.Vector3();
  function layout() {
    if (narrow()) { ipad.position.set(0, 3.4, -.6); ipad.scale.setScalar(.66); map.position.set(0, 0, 2.4); map.scale.setScalar(1); map.rotation.y = 0; }
    else { ipad.position.set(-3.4, 1.72, -.4); ipad.scale.setScalar(.74); map.position.set(3.1, 0, 1.0); map.scale.setScalar(1.08); map.rotation.y = -.16; }
  }
  function step(dt) {
    clock += dt;
    // the iPad rises into place, bobs a little, leans towards the cursor; dragged, it turns, and springs back
    ipadY.v += (120 * (0 - ipadY.p) - 14 * ipadY.v) * dt * smooth(.15, .4, clock); ipadY.p += ipadY.v * dt;
    mouse.lerp(pointer ? ndc : new THREE.Vector2(), 1 - Math.exp(-dt * 3));
    if (!drag) { spin.vx += (-60 * spin.x - 7 * spin.vx) * dt; spin.vy += (-60 * spin.y - 7 * spin.vy) * dt; spin.x += spin.vx * dt; spin.y += spin.vy * dt; }
    turn.position.y = ipadY.p + Math.sin(clock * .8) * .04;
    turn.rotation.set(-.12 + spin.x - mouse.y * .05, .32 + spin.y + mouse.x * .08, 0);
    // the map: its reader's shape grows from the middle out; the cursor leaves a fading trace; presses send rings
    let over = false;
    if (pointer && moved > 0 && !drag) { moved -= dt; over = overMap(); }
    if (over) {
      for (let i = 0; i < N; i++) { const d = Math.hypot(X[i] - hit.x, Z[i] - hit.z); if (d < .7) trace[i] = Math.min(.8, trace[i] + (1 - d / .7) ** 2 * dt * 7); }
      const c = Math.round(hit.x / SP + (CONCEPTS - 1) / 2);
      onRow && onRow(ROWS_NAMED[Math.max(0, Math.min(CONCEPTS - 1, c))]);
    }
    for (const ring of rings) ring.t += dt; while (rings.length && rings[0].t > 3.5) rings.shift();
    const fade = Math.exp(-dt / 2.6);
    for (let i = 0; i < N; i++) {
      trace[i] *= fade;
      const grow = smooth(.5 + DIST[i] * .22, 2.2 + DIST[i] * .22, clock);
      let target = (SHAPE[i] * (1 - .92 * STUCK[i])) * grow + mark[i] + trace[i] + .03 * Math.sin(X[i] * 1.6 + clock * 1.1) * Math.cos(Z[i] * 1.8 - clock * .8);
      for (const ring of rings) target += .45 * gauss(Math.hypot(X[i] - ring.x, Z[i] - ring.z) - ring.t * 3.4, .25) * Math.exp(-ring.t / 1.1);
      v[i] += (62 * (Math.min(1.2, Math.max(0, target)) - h[i]) - 8.5 * v[i]) * dt; h[i] += v[i] * dt;
      P.set(X[i], TOP - LEN / 2 - RAD + .08 + h[i] * RISE, Z[i]); M.compose(P, Q, S); pins.setMatrixAt(i, M);
      col.copy(PIN).lerp(AMBER, smooth(.3, 1.0, h[i]) * .85).lerp(PINK, Math.min(1, STUCK[i] * 1.3) * grow); pins.setColorAt(i, col);
    }
    pins.instanceMatrix.needsUpdate = true; pins.instanceColor.needsUpdate = true;
    // the camera drifts with the cursor
    const k = narrow() ? 1.45 : 1;
    cam.set(.4 + mouse.x * .55, 6.4 * k - mouse.y * .3, 15.5 * k); camera.position.lerp(cam, 1 - Math.exp(-dt * 4)); camera.lookAt(.2, 1.0, 0);
    // row labels beside the map
    const b = canvas.getBoundingClientRect();
    for (const l of labels) {
      anchor.set((l.c - (CONCEPTS - 1) / 2) * SP, TOP * .5, MD / 2 + .2); map.localToWorld(anchor); anchor.project(camera);
      l.el.style.transform = `translate(${(anchor.x + 1) / 2 * b.width}px, ${(1 - anchor.y) / 2 * b.height}px) translate(-50%, 0)`;
      l.el.style.opacity = smooth(1.4, 2.4, clock);
    }
  }
  function frame(now) {
    const dt = Math.min(.033, (now - last) / 1000); last = now;
    if (!frozen) step(dt);
    if (!frozen || dirty) { renderer.render(scene, camera); dirty = false; }
    raf = requestAnimationFrame(frame);
  }
  function resize() {
    const w = canvas.clientWidth, hh = canvas.clientHeight; renderer.setSize(w, hh, false); camera.aspect = w / hh;
    if (narrow()) camera.clearViewOffset(); else camera.setViewOffset(w, hh, 0, -hh * .16, w, hh);   // room above for the words
    camera.updateProjectionMatrix(); layout(); camera.position.set(.4, 6.4, 15.5); dirty = true;
  }
  addEventListener('resize', resize); resize();
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) { for (let i = 0; i < 240; i++) step(1 / 60); frozen = true; dirty = true; }
  raf = requestAnimationFrame(frame);
  return {
    // run for `seconds` at 60 Hz with the cursor along `path` (screen coordinates −1…1), pressing at `presses`
    // ([x, y, second]) and dragging the iPad by `spinTo` ([x, y]), then hold: for stills
    settle(seconds, {path, presses = [], spinTo} = {}) {
      frozen = true; const n = Math.round(seconds * 60), todo = presses.slice();
      if (spinTo) { spin.x = spinTo[0]; spin.y = spinTo[1]; spin.vx = spin.vy = 0; }
      for (let i = 0; i < n; i++) {
        const t = i / n;
        if (path) { const j = Math.min(path.length - 2, Math.floor(t * (path.length - 1))), f = t * (path.length - 1) - j;
          ndc.set(path[j][0] + (path[j + 1][0] - path[j][0]) * f, path[j][1] + (path[j + 1][1] - path[j][1]) * f); pointer = true; moved = .25; }
        while (todo.length && todo[0][2] <= i / 60) { const [x, y] = todo.shift(); ndc.set(x, y); pointer = true; if (overMap()) press(); }
        step(1 / 60);
      }
      pointer = false; renderer.render(scene, camera); dirty = false;
    },
    resume() { frozen = false; dirty = true; last = performance.now(); },
    stop() { cancelAnimationFrame(raf); renderer.dispose(); },
  };
}
