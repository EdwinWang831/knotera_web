// knotera.cn, first screen: a pin board, like the pin-art toy that takes the shape of a hand pressed into it.
// Each row of pins is one 结 (a concept); a pin's height is that concept's state. On load the board rises into one
// reader's shape. The cursor leaves a trace that fades, as what is not revisited does; a press sends a ring out across
// the board and leaves a lasting mark, so the shape grows from what the visitor does.
//
// Every pin follows its target height through an underdamped spring, so pressed pins overshoot a little and settle.
// The target is the reader's shape, plus marks left by presses, plus the cursor's fading trace, plus the rings, plus a
// slow breath. Pins tint towards amber as they rise. Lit by a room environment and one low sun for long soft shadows.
import * as THREE from 'three';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';

const PAPER = 0xefebe4, BOARD = 0xe4ded3, PIN = new THREE.Color(0xf8f5ef), ACCENT = new THREE.Color(0xe2a73a);
// one row per concept: the knots of a course in analysis
export const KNOTS = ['上极限', '下极限', '子列', '部分和', '级数收敛', '柯西准则', '比较判别法', '比值判别法', '根值判别法', '绝对收敛',
  '条件收敛', '一致收敛', '逐项求导', '逐项积分', '幂级数', '收敛半径', '泰勒展开', '傅里叶级数', '一致连续', 'ε–δ 定义', '偏导数', '可微性',
  '方向导数', '梯度', '隐函数', '条件极值', '拉格朗日乘数', '重积分', '变量代换', '曲线积分', '格林公式', '曲面积分', '高斯公式', '斯托克斯公式',
  '含参积分', '广义积分'];
const ROWS = KNOTS.length, SP = .24, RISE = 1.35, LEN = 1.2, RAD = .085;

const smooth = (a, b, x) => { const t = Math.min(1, Math.max(0, (x - a) / (b - a))); return t * t * (3 - 2 * t); };
const bump = (x, z, cx, cz, sx, sz) => Math.exp(-((x - cx) ** 2) / (2 * sx * sx) - ((z - cz) ** 2) / (2 * sz * sz));

// one reader's shape: well-known concepts stand high, the ones still being learned low
function readerShape(x, z, row) {
  const s = .95 * bump(x, z, -2.6, -.9, 2.1, 1.3) + .75 * bump(x, z, 2.9, .7, 1.5, 1.8) + .55 * bump(x, z, .2, 2.5, 2.9, .85)
    + .4 * bump(x, z, -5.0, 2.3, 1.1, 1.1) + .3 * bump(x, z, 5.4, -2.6, 1.3, .9);
  return Math.min(1, s * (.92 + .08 * Math.sin(row * 1.7)));
}

export function mount(canvas, {onKnot} = {}) {
  const narrow = () => canvas.clientWidth / Math.max(1, canvas.clientHeight) < .9;
  const COLS = narrow() ? 34 : 60, N = COLS * ROWS;
  const renderer = new THREE.WebGLRenderer({canvas, antialias: true});
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.0;
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.VSMShadowMap;
  const scene = new THREE.Scene(); scene.background = new THREE.Color(PAPER);
  scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), .04).texture;
  scene.add(new THREE.HemisphereLight(0xffffff, 0xd9d0c2, .55));
  const sun = new THREE.DirectionalLight(0xfff4e6, 2.1); sun.position.set(-7, 6.5, 5); sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048); sun.shadow.radius = 6; sun.shadow.blurSamples = 12; sun.shadow.bias = -.0006; sun.shadow.normalBias = .02;
  Object.assign(sun.shadow.camera, {left: -10, right: 10, top: 8, bottom: -8, near: 1, far: 30}); scene.add(sun);
  const camera = new THREE.PerspectiveCamera(34, 1, .1, 100);

  // the board, its top at y = 0; pins come up through it
  const W = COLS * SP + .7, D = ROWS * SP + .7;
  const board = new THREE.Mesh(new THREE.BoxGeometry(W, .4, D), new THREE.MeshStandardMaterial({color: BOARD, roughness: .85}));
  board.position.y = -.2; board.receiveShadow = true; scene.add(board);
  const pins = new THREE.InstancedMesh(new THREE.CapsuleGeometry(RAD, LEN, 3, 10),
    new THREE.MeshPhysicalMaterial({roughness: .28, clearcoat: .8, clearcoatRoughness: .15}), N);
  pins.castShadow = true; pins.receiveShadow = true; scene.add(pins);

  const X = new Float32Array(N), Z = new Float32Array(N), R = new Int16Array(N), DIST = new Float32Array(N), SHAPE = new Float32Array(N);
  const h = new Float32Array(N), v = new Float32Array(N), trace = new Float32Array(N), mark = new Float32Array(N);
  for (let r = 0, i = 0; r < ROWS; r++) for (let c = 0; c < COLS; c++, i++) {
    X[i] = (c - (COLS - 1) / 2) * SP; Z[i] = (r - (ROWS - 1) / 2) * SP; R[i] = r;
    DIST[i] = Math.hypot(X[i], Z[i]); SHAPE[i] = readerShape(X[i] * (60 / COLS) ** .5, Z[i], r);
  }
  const rings = [];

  // the cursor on the board
  const ray = new THREE.Raycaster(), ndc = new THREE.Vector2(), top = new THREE.Plane(new THREE.Vector3(0, 1, 0), -.6);
  const at = new THREE.Vector3(); let hover = false, moved = 0;
  canvas.addEventListener('pointermove', e => { const b = canvas.getBoundingClientRect(); ndc.set((e.clientX - b.left) / b.width * 2 - 1, -((e.clientY - b.top) / b.height) * 2 + 1); hover = true; moved = .25; });
  canvas.addEventListener('pointerleave', () => { hover = false; onKnot && onKnot(null); });
  canvas.addEventListener('pointerdown', () => { if (hover) press(); });
  function aim() { ray.setFromCamera(ndc, camera); return ray.ray.intersectPlane(top, at) && Math.abs(at.x) < W / 2 && Math.abs(at.z) < D / 2; }
  function press() {
    if (!aim()) return;
    rings.push({x: at.x, z: at.z, t: 0});
    for (let i = 0; i < N; i++) mark[i] = Math.min(.45, mark[i] + .28 * Math.exp(-((X[i] - at.x) ** 2 + (Z[i] - at.z) ** 2) / 1.1));
  }

  let clock = 0, last = performance.now(), raf = 0, frozen = false, dirty = true;
  const M = new THREE.Matrix4(), P = new THREE.Vector3(), Q = new THREE.Quaternion(), S = new THREE.Vector3(1, 1, 1), col = new THREE.Color();
  function step(dt) {
    clock += dt;
    let over = false;
    if (hover && moved > 0) {
      moved -= dt;
      if ((over = aim())) {
        for (let i = 0; i < N; i++) { const d2 = (X[i] - at.x) ** 2 + (Z[i] - at.z) ** 2; if (d2 < 1.2) trace[i] = Math.min(.9, trace[i] + (1 - d2 / 1.2) ** 2 * dt * 7); }
        onKnot && onKnot(KNOTS[Math.max(0, Math.min(ROWS - 1, Math.round(at.z / SP + (ROWS - 1) / 2)))]);
      }
    }
    const fade = Math.exp(-dt / 2.6);                    // a trace fades, as what is not revisited does
    for (const ring of rings) ring.t += dt;
    while (rings.length && rings[0].t > 4) rings.shift();
    for (let i = 0; i < N; i++) {
      trace[i] *= fade;
      const emerge = smooth(.6 + DIST[i] * .11, 2.6 + DIST[i] * .11, clock);   // the shape rises from the middle out
      let target = SHAPE[i] * emerge + mark[i] + trace[i] + .035 * Math.sin(X[i] * .8 + clock * 1.1) * Math.cos(Z[i] * .9 - clock * .8);
      for (const ring of rings) {
        const d = Math.hypot(X[i] - ring.x, Z[i] - ring.z);
        target += .5 * Math.exp(-(((d - ring.t * 5.2) / .45) ** 2)) * Math.exp(-ring.t / 1.2);
      }
      v[i] += (62 * (Math.min(1.25, Math.max(0, target)) - h[i]) - 8.5 * v[i]) * dt;
      h[i] += v[i] * dt;
      P.set(X[i], -LEN / 2 - RAD + .12 + h[i] * RISE, Z[i]); M.compose(P, Q, S); pins.setMatrixAt(i, M);
      pins.setColorAt(i, col.copy(PIN).lerp(ACCENT, smooth(.22, 1.0, h[i]) * .9));
    }
    pins.instanceMatrix.needsUpdate = true; pins.instanceColor.needsUpdate = true;
    const k = narrow() ? 1.55 : 1;
    camera.position.set(Math.sin(clock * .08) * .9, 10.2 * k, 12.6 * k); camera.lookAt(0, -.3, .4);
    return over;
  }
  function frame(now) {
    const dt = Math.min(.033, (now - last) / 1000); last = now;
    if (!frozen) step(dt);
    if (!frozen || dirty) { renderer.render(scene, camera); dirty = false; }   // a still is drawn once, not every frame
    raf = requestAnimationFrame(frame);
  }
  function resize() {
    const w = canvas.clientWidth, hh = canvas.clientHeight; renderer.setSize(w, hh, false); camera.aspect = w / hh;
    // the board sits low and to the right, leaving the top left to the words
    if (narrow()) camera.clearViewOffset(); else camera.setViewOffset(w, hh, -w * .16, -hh * .2, w, hh);
    camera.updateProjectionMatrix();
  }
  addEventListener('resize', resize); resize();
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) { for (let i = 0; i < 300; i++) step(1 / 60); frozen = true; }
  raf = requestAnimationFrame(frame);
  return {
    press,
    // run the simulation for `seconds` at 60 Hz, the cursor moving along `path` (screen coordinates −1…1) and
    // pressing at `presses` ([x, y, second]), then hold: for stills
    settle(seconds, {path, presses = []} = {}) {
      frozen = true; const n = Math.round(seconds * 60), todo = presses.slice();
      for (let i = 0; i < n; i++) {
        const t = i / n;
        if (path) { const j = Math.min(path.length - 2, Math.floor(t * (path.length - 1))), f = t * (path.length - 1) - j;
          ndc.set(path[j][0] + (path[j + 1][0] - path[j][0]) * f, path[j][1] + (path[j + 1][1] - path[j][1]) * f); hover = true; moved = .25; }
        while (todo.length && todo[0][2] <= i / 60) { const [x, y] = todo.shift(); ndc.set(x, y); hover = true; press(); }
        step(1 / 60);
      }
      hover = false; renderer.render(scene, camera); dirty = false;
    },
    resume() { frozen = false; dirty = true; last = performance.now(); },
    stop() { cancelAnimationFrame(raf); renderer.dispose(); },
  };
}
