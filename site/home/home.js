// knotera.cn, the home page: one scene, told in seven chapters that play by themselves.
//
//   0 开场      An iPad with knotera's reader beside the reader's knowledge map: a pin board, a column of pins per
//               concept, each pin's height how well that part is known, pink where the reader is stuck. A question is
//               typed, a light takes it to 上极限's column (the AI reads the map first), and an answer for this reader
//               comes back.
//   1 记下来    Each thing done on the page (a mark, a question, asking the AI, a self-test, 弄懂了) flies into
//               上极限's column; then the column's six rows are named.
//   2 KIR      The map lifts off what it is made of: KIR on glass (a node per concept, lines between related ones,
//               judgments about the reader) above the raw interactions, which lie on the paper along time.
//   3 对症下药  Two students ask the same question. The map turns into each one's, column by column; the question's
//               light reads that student's column, and the answer is written out for them.
//   4 会松      Thirty days: what is not touched sinks; each review makes it sink slower.
//   5 RSI      Explanations are tried on 一致收敛 a round at a time (taught, tested, recorded, the rule rewritten);
//               the one that works is kept in KIR and used again on 逐项积分.
//   6 每个人    The camera rises over everyone's maps, each at work on its own; then 个人知识演化引擎.
//
// 自动浏览 starts when the page is ready and stops at the last chapter. Manual navigation pauses it.
// The button resumes the story. Everything in a chapter is a function of its own time: the camera (fitted to the room its
// words leave), the map, which layers show and how far they have grown, and the words placed on the scene. Going from
// one chapter to the next blends the end of the one into the start of the other while the camera moves.
// Two themes: dark by default (the scene at night, where what glows blooms) and light (paper and daylight).
import * as THREE from 'three';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { SCREEN, drawReader } from '../stage/reader.js';
import { CONCEPTS, DIMS, LIM, UNI, TERM, NAMED, C, DEPTH, SP, RISE, LEN, RAD, TOP, MW, MD, KNOWN, PITCH_X, PITCH_Z, Y_MAP, Y_KIR,
  nodeZ, RELATED, KIND, PAPER, PIN, AMBER, PINK, BLUE, GREEN, clamp01, smooth, lerp, gauss, hash, reader, apply, clone, assign,
  mix, YOU, EVENTS, YOU_READ, LIN, ZHOU, REVIEWS, DAYS, hold, ROUNDS, YOU_LATER, METHODS, methodFace, roundedRect, haloTexture,
  canvasTexture } from './story.js';

// light: paper and daylight. dark: the same scene at night, where what glows blooms; its background is tone-mapped
// along with the scene, so it is set lighter: #272320 comes out as the page's #14110e.
const THEMES = {
  light: {bg: PAPER, sky: .5, sun: 2.0, env: 1, slab: 0xe5dfd4, low: PIN, shadow: .11, body: 0xd6d7da, screen: 1, card: 0xffffff,
    glow: 1, glass: 0xe6ebff, glassOpacity: .5, edge: 0x8f9ac8, stem: 0xb3a796},
  dark: {bg: 0x272320, sky: .2, sun: .9, env: .45, slab: 0x26221d, low: new THREE.Color(0x3c4157), shadow: .35, body: 0x8a8c92, screen: .9,
    card: 0xcbc4b9, glow: 2.4, glass: 0x8ea2ff, glassOpacity: .1, edge: 0x7c8bd0, stem: 0x3c4157},
};

// ---------- the chapters, and when things happen in each (seconds into it) ----------
const DUR = [5.4, 7.4, 6.8, 12.8, 7.6, 10.8, 6.6], LAST = DUR.length - 1;
const MOVE = 1.5, HOLD = 1.6;        // the camera's move from one chapter to the next; how long 自动浏览 waits after one
// 0: the question typed, a light to 上极限 (the map read first), the answer back
const ASK = '上极限为什么一定存在？';
const ANSWER = '你上次卡在「ε 刻画」。先看反例：aₙ = (−1)ⁿ，−1 附近也有无穷多项，可它右边还有无穷多个 1，所以 −1 不是上极限。';
const INTRO = {type: [.9, 2.2], out: [2.5, 3.3], back: [3.9, 4.6]};
// 1: each thing done, its light's flight, and the column's rows named
const evT = i => .5 + i * 1.0, FLYT = .7, ROWS_AT = 5.9;
// 2: KIR growing under the lifted map, then the judgments
const GROW = {lift: [0, 1.3], plate: [.5, 1.5], nodes: [1.0, 2.2], rel: [1.8, 3.0], events: [2.2, 3.6], wires: [3.0, 4.4], names: [2.0, 2.6], judge: 4.4};
// 3: each student's turn (from its start): the map turns into theirs, the question, the map read, the answer written
const TURN_AT = [0, 6.5], TURN = {type: [1.0, 2.0], out: [2.2, 2.9], back: [3.1, 3.7], write: [3.8, 5.9]};
const STUDENTS = [
  {name: '小林', state: '卡在 ε 刻画', cls: 'stuck', color: PINK, screen: '先看一个反例：aₙ = (−1)ⁿ 没有极限，可上极限照样存在，等于 1。'},
  {name: '小周', state: '已经会用', cls: 'known', color: AMBER, screen: '三步：βₖ = sup{aₙ : n ≥ k} 单调减少；单调数列必有极限。'},
];
// 4: the thirty days
const DAYS_AT = [.6, 7.0], dayAt = t => DAYS * clamp01((t - DAYS_AT[0]) / (DAYS_AT[1] - DAYS_AT[0]));
// 5: rounds of trying an explanation on 一致收敛, then the kept rule used on 逐项积分
const RSI = {loop: [1.0, 2.2], round: i => 2.4 + i * 2.0, move: [8.6, 9.4], use: 9.7};
const roundDone = i => i < 3 ? RSI.round(i) + 1.4 : RSI.use;      // when the light of each lands
// 6: everyone's maps rise; then the name
const ALL = {rise: [.6, 3.6], end: 4.6};

// how each chapter is seen: keyframes of what must be in view, from where (azimuth and elevation in degrees), and how
// close (zoom). Between keyframes the camera eases in, or moves at an even pace if the next one says `even`.
const CAMS = [
  [{t: 0, focus: 'open', view: [1, 19]}, {t: 5.4, focus: 'open', view: [3, 18], zoom: .96, even: true}],
  [{t: 0, focus: 'record', view: [1, 14]}, {t: 5.4, focus: 'record', view: [3, 14], zoom: .97, even: true},
    {t: 6.8, focus: 'column', view: [20, 30], pad: [110, 0, 0, 0]}],
  [{t: 0, focus: 'stack', view: [-32, 15], pad: [0, 170, 0, 0]}, {t: 6.8, focus: 'stack', view: [-25, 16], pad: [0, 170, 0, 0], even: true}],
  [{t: 0, focus: 'ask', view: [26, 12]}, {t: 12.8, focus: 'ask', view: [13, 13], even: true}],
  [{t: 0, focus: 'days', view: [-4, 44]}, {t: 7.6, focus: 'days', view: [2, 46], zoom: .96, even: true}],
  [{t: 0, focus: 'stack5', view: [-38, 13], pad: [0, 170, 0, 0]}, {t: 10.8, focus: 'stack5', view: [-31, 14], pad: [0, 170, 0, 0], even: true}],
  [{t: 0, focus: 'near', view: [8, 38]}, {t: 3.2, focus: 'field', view: [11, 56]}, {t: 6.6, focus: 'field', view: [13, 57], zoom: .97, even: true}],
];
// narrow windows (phones, tablets standing up) put the words on top and the iPad above the map; the CSS uses this query
const NARROW = '(max-width: 859px), (max-aspect-ratio: 11/10)';
// short wide windows (most laptops, once the browser's bars are counted) put the opening's words beside the scene too
const SIDE = '(min-aspect-ratio: 7/4) and (min-width: 860px)';
const LAYOUT = {
  wide: {ipad: [-3.4, 1.72, -.4], turn: .32, map: [3.1, 0, 1.0], mapTurn: -.16, fov: 30},
  narrow: {ipad: [0, 2.9, -2.4], turn: 0, map: [0, 0, 1.6], mapTurn: 0, fov: 36},
};
// what a chapter shows, as numbers that blend from one chapter to the next
const KEYS = ['ipad', 'lift', 'plate', 'nodes', 'rel', 'events', 'wires', 'names', 'dims', 'iso', 'layers', 'loop', 'field', 'veil', 'uni'];

export function mount(canvas, {pageSrc = new URL('../stage/assets/page-1.jpg', import.meta.url).href} = {}) {
  const root = document.documentElement, $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
  const narrowQ = matchMedia(NARROW), sideQ = matchMedia(SIDE), reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  let theme = root.dataset.theme === 'light' ? 'light' : 'dark', th = THEMES[theme];
  let lay = narrowQ.matches ? LAYOUT.narrow : LAYOUT.wide, dpr = Math.min(devicePixelRatio || 1, 2);

  // ---------- the stage ----------
  const renderer = new THREE.WebGLRenderer({canvas, antialias: true});
  renderer.setPixelRatio(dpr);
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.VSMShadowMap;
  const scene = new THREE.Scene(); scene.background = new THREE.Color(th.bg);
  scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), .04).texture;
  const sky = new THREE.HemisphereLight(0xffffff, 0xd9d0c2, th.sky); scene.add(sky);
  const sun = new THREE.DirectionalLight(0xfff4e6, th.sun); sun.position.set(-5, 10, 7).normalize().multiplyScalar(40); sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048); sun.shadow.radius = 8; sun.shadow.blurSamples = 12; sun.shadow.bias = -.0006; sun.shadow.normalBias = .02;
  Object.assign(sun.shadow.camera, {left: -11, right: 11, top: 11, bottom: -11, near: 10, far: 90}); scene.add(sun);
  // the paper: unseen, but it takes shadows, and hides what sinks below it
  const floorGeo = new THREE.PlaneGeometry(400, 400);
  const under = new THREE.Mesh(floorGeo, new THREE.MeshBasicMaterial({colorWrite: false})); under.renderOrder = -1;
  const floor = new THREE.Mesh(floorGeo, new THREE.ShadowMaterial({opacity: th.shadow})); floor.receiveShadow = true;
  for (const f of [under, floor]) { f.rotation.x = -Math.PI / 2; scene.add(f); }
  const camera = new THREE.PerspectiveCamera(lay.fov, 1, .1, 400);
  let composer = null;
  function draw() {
    if (theme !== 'dark') { renderer.render(scene, camera); return; }
    if (!composer) {
      composer = new EffectComposer(renderer);
      composer.addPass(new RenderPass(scene, camera));
      composer.addPass(new UnrealBloomPass(new THREE.Vector2(innerWidth, innerHeight), .8, .5, .9));
      composer.addPass(new OutputPass());
    }
    composer.render();
  }
  const M = new THREE.Matrix4(), P0 = new THREE.Vector3(), Q0 = new THREE.Quaternion(), ONE = new THREE.Vector3(1, 1, 1), S = new THREE.Vector3();
  const A = new THREE.Vector3(), B = new THREE.Vector3(), D = new THREE.Vector3(), va = new THREE.Vector3(), vb = new THREE.Vector3();
  const col = new THREE.Color(), ball = new THREE.SphereGeometry(1, 16, 12), halo = haloTexture();
  // materials whose colour is a light: brighter at night, so that they bloom
  const lights = [];
  const lightMat = (color, opacity = 1) => {
    const m = new THREE.MeshBasicMaterial({color: color.clone().multiplyScalar(th.glow), transparent: true, opacity, toneMapped: false});
    lights.push({m, c: color.clone()}); return m;
  };

  // ---------- the iPad, showing knotera's reader ----------
  const IPAD_AT = new THREE.Vector3();
  const ipad = new THREE.Group(), turn = new THREE.Group(); ipad.add(turn); ipad.scale.setScalar(.74); scene.add(ipad);
  const bodyMat = new THREE.MeshPhysicalMaterial({color: th.body, metalness: .85, roughness: .3, clearcoat: .3, envMapIntensity: th.env});
  const body = new THREE.Mesh(new RoundedBoxGeometry(6.2, 4.47, .16, 6, .3), bodyMat); body.castShadow = true; turn.add(body);
  const glass = new THREE.Mesh(roundedRect(6.02, 4.29, .22), new THREE.MeshPhysicalMaterial({color: 0x0d0d0f, roughness: .12, clearcoat: 1, clearcoatRoughness: .05}));
  glass.position.z = .081; turn.add(glass);
  const screenCanvas = document.createElement('canvas'); screenCanvas.width = SCREEN.w; screenCanvas.height = SCREEN.h;
  const sctx = screenCanvas.getContext('2d'), screenTex = new THREE.CanvasTexture(screenCanvas);
  screenTex.colorSpace = THREE.SRGBColorSpace; screenTex.anisotropy = renderer.capabilities.getMaxAnisotropy();
  const screen = new THREE.Mesh(roundedRect(5.78, 4.05, .14), new THREE.MeshPhysicalMaterial({color: 0x000000, emissive: 0xffffff,
    emissiveMap: screenTex, emissiveIntensity: th.screen, roughness: .14, clearcoat: 1, clearcoatRoughness: .04}));
  screen.material.toneMapped = false; screen.position.z = .083; turn.add(screen);
  const page = new Image(); let pageReady = false, shownKey = '', spots = {};
  page.onload = () => { pageReady = true; shownKey = ''; }; page.onerror = () => { pageReady = true; }; page.src = pageSrc;
  function showReader(state) {
    const key = JSON.stringify(state) + pageReady; if (key === shownKey) return;
    shownKey = key; spots = drawReader(sctx, pageReady ? page : null, state); screenTex.needsUpdate = true;
  }
  // a place on the screen, in the world
  const spotWorld = (name, out) => { const [x, y] = spots[name] || spots.ask; return screen.localToWorld(out.set((x / SCREEN.w - .5) * 5.78, (.5 - y / SCREEN.h) * 4.05, .02)); };

  // ---------- the knowledge map, on a base that also holds what lies under it and the other students' maps ----------
  const base = new THREE.Group(); base.scale.setScalar(1.08); scene.add(base);
  const map = new THREE.Group(); base.add(map);
  const slabGeo = new RoundedBoxGeometry(MW + .4, TOP, MD + .4, 4, .06);
  const slabMat = new THREE.MeshStandardMaterial({color: th.slab, roughness: .85, envMapIntensity: th.env});
  const slab = new THREE.Mesh(slabGeo, slabMat); slab.position.y = TOP / 2; slab.castShadow = slab.receiveShadow = true; map.add(slab);
  const pinMat = new THREE.MeshPhysicalMaterial({roughness: .28, clearcoat: .8, clearcoatRoughness: .15, envMapIntensity: th.env});
  const N = C * DEPTH, pins = new THREE.InstancedMesh(new THREE.CapsuleGeometry(RAD, LEN, 3, 12), pinMat, N);
  pins.castShadow = pins.receiveShadow = true; pins.frustumCulled = false; map.add(pins);
  const X = new Float32Array(N), Z = new Float32Array(N), COL = new Int16Array(N), DIM = new Int16Array(N), DIST = new Float32Array(N);
  const h = new Float32Array(N), v = new Float32Array(N), trace = new Float32Array(N);
  const colX = c => (c - (C - 1) / 2) * SP, rowZ = d => ((DEPTH - 1) / 2 - d) * SP;
  for (let c = 0, i = 0; c < C; c++) for (let d = 0; d < DEPTH; d++, i++) { X[i] = colX(c); Z[i] = rowZ(d); COL[i] = c; DIM[i] = d >> 1; DIST[i] = Math.hypot(X[i], Z[i]); }
  const pinTop = (c, j, out) => map.localToWorld(out.set(colX(c), TOP + .08 + h[c * DEPTH + 2 * j + 1] * RISE, rowZ(2 * j + .5)));
  const pinColor = (out, height, stuck) => out.copy(th.low).lerp(AMBER, smooth(.3, 1.0, height) * .85).lerp(PINK, Math.min(1, stuck * 1.2));

  // ---------- KIR, under the lifted map: a node per concept on glass, lines between related ones, and below, on the
  // paper, the raw interactions, each wired up to its concept ----------
  const kir = new THREE.Group(); kir.visible = false; base.add(kir);
  const glassMat = new THREE.MeshPhysicalMaterial({color: th.glass, transparent: true, opacity: 0, roughness: .2, depthWrite: false});
  const plate = new THREE.Mesh(new RoundedBoxGeometry(MW + .4, .05, MD + .4, 2, .02), glassMat); plate.position.y = Y_KIR; plate.renderOrder = 2;
  const edgeMat = new THREE.LineBasicMaterial({color: th.edge, transparent: true, opacity: 0});
  const rim = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(MW + .4, .05, MD + .4)), edgeMat); rim.position.y = Y_KIR;
  const rawRim = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(MW + .4, .001, MD + .4)), edgeMat); rawRim.position.y = .004;
  kir.add(plate, rim, rawRim);
  const nodePos = CONCEPTS.map((_, c) => new THREE.Vector3(colX(c), Y_KIR + .045, nodeZ(c)));
  const nodeGeo = new THREE.CylinderGeometry(1, 1, .035, 28);
  const nodes = nodePos.map(p => { const m = new THREE.Mesh(nodeGeo, new THREE.MeshBasicMaterial({toneMapped: false, transparent: true})); m.position.copy(p); kir.add(m); return m; });
  const ring = new THREE.Mesh(new THREE.TorusGeometry(.19, .009, 8, 48), lightMat(AMBER)); ring.rotation.x = Math.PI / 2; kir.add(ring);
  const stemGeo = new THREE.CylinderGeometry(1, 1, 1, 6).translate(0, .5, 0);
  const stemMat = new THREE.MeshBasicMaterial({color: th.stem, transparent: true, opacity: .55, toneMapped: false}), stemHot = lightMat(AMBER);
  const stems = nodePos.map(p => { const m = new THREE.Mesh(stemGeo, stemMat); m.position.set(p.x, Y_KIR + .06, p.z); kir.add(m); return m; });
  const arcGeo = (a, b, lift, r) => { const m = a.clone().add(b).multiplyScalar(.5); m.y += lift; return new THREE.TubeGeometry(new THREE.QuadraticBezierCurve3(a, m, b), 24, r, 6, false); };
  const relMat = lightMat(new THREE.Color(0x7487dc), .9);
  const rels = RELATED.map(([a, b]) => { const m = new THREE.Mesh(arcGeo(nodePos[a], nodePos[b], .2, .008), relMat); kir.add(m); return m; });
  const RAW = [];
  for (let c = 0; c < C; c++) {
    const kinds = c === LIM ? ['mark', 'test', 'ask', 'doubt', 'mark', 'mark'] : c === UNI ? ['test', 'test', 'ask', 'test', 'doubt']
      : Array.from({length: 1 + Math.floor(hash(c, 3, 9) * 3.4)}, (_, k) => ['mark', 'mark', 'doubt', 'ask', 'test'][Math.floor(hash(c, k, 11) * 5)]);
    kinds.forEach((kind, k) => RAW.push({c, k, kind, p: new THREE.Vector3(colX(c) + (hash(c, k, 4) - .5) * .1, .06, MD / 2 - .16 - k / Math.max(1, kinds.length - 1) * (MD - .5))}));
  }
  const rawCore = new THREE.InstancedMesh(ball, new THREE.MeshBasicMaterial({toneMapped: false}), RAW.length); rawCore.frustumCulled = false; kir.add(rawCore);
  const rawHalo = RAW.map(r => { const s = new THREE.Sprite(new THREE.SpriteMaterial({map: halo, depthWrite: false, toneMapped: false})); s.position.copy(r.p); kir.add(s); return s; });
  const rawWires = RAW.map(r => { const m = new THREE.Mesh(new THREE.TubeGeometry(new THREE.LineCurve3(r.p, nodePos[r.c]), 8, .003, 4, false), lightMat(KIND[r.kind], .5)); kir.add(m); return m; });
  function colorRaw() {
    RAW.forEach((r, i) => { col.copy(KIND[r.kind]).multiplyScalar(th.glow); rawCore.setColorAt(i, col); rawHalo[i].material.color.copy(col); });
    rawCore.instanceColor.needsUpdate = true;
  }
  colorRaw();
  // a tube shown up to f of its length
  const reveal = (mesh, f) => {
    const g = mesh.geometry, per = 6 * g.parameters.radialSegments;
    g.setDrawRange(0, Math.round(f * g.index.count / per) * per); mesh.visible = f > .002;
  };

  // ---------- RSI: the loop that teaches, tests, records and rewrites, through the layers at 一致收敛 ----------
  const lx = colX(UNI), lz = nodeZ(UNI);
  const loopCurve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(lx, Y_MAP + 1.62, .3), new THREE.Vector3(lx, Y_MAP + .9, 2.2), new THREE.Vector3(lx, 1.1, 2.35),
    new THREE.Vector3(lx, .14, MD / 2 - .12), new THREE.Vector3(lx, Y_KIR - .35, .7), new THREE.Vector3(lx, Y_KIR + .12, lz),
    new THREE.Vector3(lx, Y_KIR + .55, -1.4), new THREE.Vector3(lx, Y_MAP + .9, -2.25), new THREE.Vector3(lx, Y_MAP + 1.62, -.9)], true, 'centripetal');
  const loop = new THREE.Mesh(new THREE.TubeGeometry(loopCurve, 220, .017, 8, true), lightMat(AMBER, .9)); kir.add(loop);
  const arrows = [.15, .4, .66, .9].map(u => {
    const m = new THREE.Mesh(new THREE.ConeGeometry(.055, .16, 16), lightMat(AMBER)); m.position.copy(loopCurve.getPointAt(u));
    m.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), loopCurve.getTangentAt(u)); kir.add(m); return m;
  });
  const RUN = 3, TAIL = 24, RUN_COLOR = [AMBER, GREEN, BLUE];
  const runners = new THREE.InstancedMesh(ball, new THREE.MeshBasicMaterial({toneMapped: false}), RUN * TAIL); runners.frustumCulled = false; kir.add(runners);
  const colorRunners = () => { for (let i = 0; i < RUN * TAIL; i++) runners.setColorAt(i, col.copy(RUN_COLOR[Math.floor(i / TAIL)]).multiplyScalar(th.glow)); runners.instanceColor.needsUpdate = true; };
  colorRunners();
  // the explanations tried: a card each, above the column they are tried on
  const methodGeo = roundedRect(1.3, .81, .08), cardMats = [];
  const methods = METHODS.map(m => {
    const faces = [false, true].map(done => canvasTexture(500, 312, ctx => methodFace(ctx, m, done), renderer));
    const mat = new THREE.MeshBasicMaterial({map: faces[0], color: th.card, toneMapped: false, transparent: true, side: THREE.DoubleSide}); cardMats.push(mat);
    const mesh = new THREE.Mesh(methodGeo, mat); mesh.castShadow = true; mesh.visible = false; scene.add(mesh);
    return {faces, mesh};
  });
  const slot = (c, out) => base.localToWorld(out.set(colX(c), Y_MAP + 2.3, .2));

  // ---------- everyone's maps around yours, each with heights and stuck places of its own, and each at work ----------
  const field = new THREE.Group(); field.visible = false; base.add(field);
  const PLOTS = [];
  for (let gx = -6; gx <= 6; gx++) for (let gz = -4; gz <= 4; gz++) if (gx || gz) PLOTS.push({x: gx * PITCH_X, z: gz * PITCH_Z, dist: Math.hypot(gx, gz * 1.4)});
  const FN = PLOTS.length * N, FAR = Math.max(...PLOTS.map(s => s.dist));
  const fieldPins = new THREE.InstancedMesh(new THREE.CapsuleGeometry(RAD, LEN, 1, 6), pinMat, FN);
  const fieldSlabs = new THREE.InstancedMesh(slabGeo, slabMat, PLOTS.length);
  fieldSlabs.castShadow = fieldSlabs.receiveShadow = true;    // the pins of the field cast none: there are too many
  fieldPins.frustumCulled = fieldSlabs.frustumCulled = false;
  field.add(fieldPins, fieldSlabs);
  const FH = new Float32Array(FN), FS = new Float32Array(FN);
  PLOTS.forEach((s, k) => {
    const f = .3 + hash(k, 1, 5) * .5, ph = hash(k, 2, 5) * 6.3, lift = .55 + hash(k, 6, 5) * .45;
    const known = KNOWN.map((_, c) => Math.min(1, lift * (.45 + .55 * (.5 + .5 * Math.sin(c * f + ph))) * (.75 + .3 * hash(k, c, 8))));
    const edits = {[Math.floor(hash(k, 3, 5) * C)]: {h: [null, .12], s: [0, .9]}};
    if (hash(k, 4, 5) > .45) edits[Math.floor(hash(k, 5, 5) * C)] = {h: [null, .16], s: [0, .8]};
    const r = reader(known, 30 + k, edits);
    for (let i = 0; i < N; i++) { const j = COL[i] * 6 + DIM[i]; FH[k * N + i] = r.H[j] * (i & 1 ? .95 : 1); FS[k * N + i] = r.S[j]; }
  });
  const colorField = () => { for (let i = 0; i < FN; i++) fieldPins.setColorAt(i, pinColor(col, FH[i], FS[i])); fieldPins.instanceColor.needsUpdate = true; };
  colorField();
  // a matrix that only moves and scales (s across, sy up)
  const setT = (a, i, x, y, z, s = 1, sy = 1) => { const o = i * 16; a.fill(0, o, o + 16); a[o] = a[o + 10] = s; a[o + 5] = sy; a[o + 15] = 1; a[o + 12] = x; a[o + 13] = y; a[o + 14] = z; };
  const riseOf = (s, f) => smooth(s.dist / FAR * .55, s.dist / FAR * .55 + .45, f);
  let fieldAt = -1;
  function placeField(f) {
    if (Math.abs(f - fieldAt) < 1e-4) return;
    fieldAt = f; field.visible = f > .001;
    const ext = 11 + 41 * smooth(0, .3, f), sc = sun.shadow.camera;     // the shadows have to cover the field
    if (sc.right !== ext) { sc.left = sc.bottom = -ext; sc.right = sc.top = ext; sc.updateProjectionMatrix(); }
    if (!field.visible) return;
    const pm = fieldPins.instanceMatrix.array, sm = fieldSlabs.instanceMatrix.array;
    PLOTS.forEach((s, k) => {
      // they rise out of the paper, nearest first
      const up = riseOf(s, f), sink = (1 - up) * 1.7;
      setT(sm, k, s.x, TOP / 2 - sink, s.z);
      for (let i = 0; i < N; i++) setT(pm, k * N + i, s.x + X[i], TOP - LEN / 2 - RAD + .08 + FH[k * N + i] * RISE * up - sink, s.z + Z[i]);
    });
    fieldPins.instanceMatrix.needsUpdate = fieldSlabs.instanceMatrix.needsUpdate = true;
  }
  // a light on most maps, rising from one of its columns now and then: each map learning on its own
  const BEACONS = [];
  PLOTS.forEach((s, k) => {
    if (hash(k, 7, 7) > .8) return;
    const q = hash(k, 11, 7);
    BEACONS.push({s, x: s.x + colX(Math.floor(hash(k, 8, 7) * C)), z: s.z + rowZ(Math.floor(hash(k, 9, 7) * DEPTH)), up: 1.2 + hash(k, 10, 7) * 2.6,
      color: q < .42 ? BLUE : q < .9 ? AMBER : PINK, phase: hash(k, 12, 7) * 9, period: 3 + hash(k, 13, 7) * 3.5});
  });
  const beams = new THREE.InstancedMesh(new THREE.CylinderGeometry(.014, .014, 1, 6).translate(0, .5, 0), new THREE.MeshBasicMaterial({toneMapped: false, transparent: true, opacity: .6}), BEACONS.length);
  const beads = new THREE.InstancedMesh(ball, new THREE.MeshBasicMaterial({toneMapped: false}), BEACONS.length);
  beams.frustumCulled = beads.frustumCulled = false; field.add(beams, beads);
  const colorBeacons = () => {
    BEACONS.forEach((b, i) => { col.copy(b.color).multiplyScalar(th.glow); beams.setColorAt(i, col); beads.setColorAt(i, col); });
    beams.instanceColor.needsUpdate = beads.instanceColor.needsUpdate = true;
  };
  colorBeacons();
  function placeBeacons(f) {
    if (!field.visible) return;
    const bm = beams.instanceMatrix.array, dm = beads.instanceMatrix.array;
    BEACONS.forEach((b, i) => {
      const cyc = ((clock + b.phase) % b.period) / b.period, on = smooth(.6, 1, riseOf(b.s, f)) * (1 - smooth(.72, 1, cyc));
      const up = b.up * smooth(0, .35, cyc), y0 = 1.25;
      setT(bm, i, b.x, y0, b.z, on > .01 ? 1 : 0, Math.max(.001, up * on));
      setT(dm, i, b.x, y0 + up, b.z, .085 * on, .085 * on);
    });
    beams.instanceMatrix.needsUpdate = beads.instanceMatrix.needsUpdate = true;
  }

  // ---------- lights that carry what happens between the page and the map ----------
  const flyers = [0, 1, 2].map(() => {
    const g = new THREE.Group();
    const orb = new THREE.Mesh(ball, new THREE.MeshBasicMaterial({toneMapped: false})); orb.scale.setScalar(.06);
    const glow = new THREE.Sprite(new THREE.SpriteMaterial({map: halo, depthWrite: false, toneMapped: false})); glow.scale.setScalar(.5);
    const trail = new THREE.InstancedMesh(ball, new THREE.MeshBasicMaterial({toneMapped: false}), 44); trail.frustumCulled = false;
    g.add(orb, glow); scene.add(g, trail); g.visible = trail.visible = false;
    return {g, orb, glow, trail};
  });
  const bez = (a, b, d, e, out) => out.copy(a).multiplyScalar((1 - e) ** 2).addScaledVector(b, 2 * (1 - e) * e).addScaledVector(d, e * e);
  function fly(f, drop) {
    // from where it happened (a place on the screen, a card, or above) to the top of the pins it changes, over an arc;
    // a light going `back` makes the trip the other way
    pinTop(drop.c, drop.j, D);
    if (drop.from && drop.from.isVector3) A.copy(drop.from); else if (drop.from) spotWorld(drop.from, A); else A.copy(D).add(va.set(0, 3.2, 0));
    if (drop.back) { B.copy(A); A.copy(D); D.copy(B); }
    B.copy(A).add(D).multiplyScalar(.5); B.y = Math.max(A.y, D.y) + (drop.from && !drop.from.isVector3 ? 1.4 : .3);
    const e = drop.u * drop.u * (3 - 2 * drop.u);
    bez(A, B, D, e, f.g.position);
    for (const m of [f.orb.material, f.glow.material, f.trail.material]) m.color.copy(drop.color).multiplyScalar(th.glow);
    // a tapering streak behind it, of small spheres close enough to read as one line
    for (let k = 0; k < 44; k++) { bez(A, B, D, Math.max(0, e - (k + 1) * .006), P0); f.trail.setMatrixAt(k, M.compose(P0, Q0, S.setScalar(.034 * (1 - k / 44) ** .7))); }
    f.trail.instanceMatrix.needsUpdate = true; f.g.visible = f.trail.visible = true;
  }

  // ---------- words on the scene, and on the page ----------
  const layer = $('#labels'), wiresSvg = $('#wires'), veil = $('#veil'), tip = $('#tip'), tipName = $('#tip b'), tipState = $('#tip small');
  const tag = (cls, html) => { const e = document.createElement('div'); e.className = cls; e.innerHTML = html; layer.appendChild(e); return e; };
  const names = NAMED.map(c => ({c, e: tag('row-label', CONCEPTS[c])}));
  const dims = DIMS.map((d, j) => ({j, e: tag('dim-label', d)}));
  const layerTags = [tag('layer', '<b>知识地图</b>你看到的'), tag('layer kir', '<b>KIR 知识中间层</b>知识点 · 关系 · 关于你的判断'), tag('layer', '<b>原始交互</b>每一次划线、提问、自测')];
  const stepTags = [tag('map-tag step', '① 讲 · 换一种讲法'), tag('map-tag step', '② 测 · 做一道自测')];
  const lookTag = tag('map-tag look', ''), whoTag = tag('map-tag who', ''), youTag = tag('map-tag you', '你的知识地图');
  const chat0 = $('#chat0'), chatQ = $('#chat0 .q'), chatA = $('#chat0 .a');
  const answer = $('#answer'), ansQ = $('#answer .q'), ansA = $('#answer .a'), asker = $('#answer .asker'), bodies = $$('#answer .body');
  const copies = $$('.chap'), evItems = $$('.events li'), rowsNote = $('.rows-note'), jcards = $$('#judgments .jcard'), asides = $$('.aside');
  const dayNum = $('#day'), curveNow = $('#curve-now'), curveDot = $('#curve-dot');
  const judge5 = $('#judge5'), judge5State = $('#judge5 .state'), judge5Ev = $('#judge5 .ev'), rule5 = $('#rule5'), ruleItems = $$('#rule5 li');
  const bar = $('#bar'), barBtns = $$('#bar ol button'), playButton = $('#bar .play'), playLabel = $('#bar .play span'), nextLabel = $('#bar .next span');
  let loader = $('#loader');
  // the chart of 上极限's hold over the 30 days, and of one look never repeated
  const path = f => Array.from({length: 301}, (_, i) => `${i ? 'L' : 'M'}${(12 + i / 300 * 276).toFixed(1)} ${(100 - f(i / 10) * 84).toFixed(1)}`).join('');
  $('#curve-all').setAttribute('d', path(d => hold(LIM, d))); curveNow.setAttribute('d', path(d => hold(LIM, d)));
  $('#curve-once').setAttribute('d', path(d => .5 ** (d / 3)));
  const curveLen = curveNow.getTotalLength(); curveNow.style.strokeDasharray = `${curveLen} ${curveLen}`;
  const project = (p, out) => { p.project(camera); out[0] = (p.x + 1) / 2 * innerWidth; out[1] = (1 - p.y) / 2 * innerHeight; return out; };
  const xy = [0, 0];
  // a tag at (x, y), held by the point (ax, ay) of itself (0…1 of its width and height), kept inside the window
  function place(el, x, y, ax, ay) {
    const w = el._w || (el._w = el.offsetWidth), hh = el._h || (el._h = el.offsetHeight);
    const left = Math.max(8, Math.min(innerWidth - w - 8, x - ax * w)), top = Math.max(60, Math.min(innerHeight - hh - 70, y - ay * hh));
    el.style.transform = `translate(${left}px,${top}px)`;
  }
  // lines on the page from a card to where in the scene its judgment points
  const NS = 'http://www.w3.org/2000/svg', wires = [], wireRects = new Map();
  function wire(from, to, color, vis, main = true) {
    const p = document.createElementNS(NS, 'path'); p.setAttribute('fill', 'none'); p.setAttribute('stroke', color);
    p.setAttribute('stroke-width', main ? 1.6 : 1); if (!main) p.setAttribute('stroke-dasharray', '3 4');
    const dot = document.createElementNS(NS, 'circle'); dot.setAttribute('r', main ? 3.2 : 2); dot.setAttribute('fill', color);
    wiresSvg.append(p, dot); wires.push({p, dot, from, to, vis});
  }
  const nodeAt = c => () => base.localToWorld(va.copy(nodePos[c]));
  const rawAt = (c, k) => { const r = RAW.find(r => r.c === c && r.k === k); return () => base.localToWorld(va.copy(r.p)); };
  jcards.forEach((el, i) => {
    const color = getComputedStyle(el).getPropertyValue('--c').trim(), vis = () => sk === 2 ? smooth(GROW.judge + i * .55, GROW.judge + i * .55 + .35, st) : 0;
    wire(el, nodeAt(LIM), color, vis);
    for (const k of el.dataset.ev.split(',').map(Number)) wire(el, rawAt(LIM, k), color, vis, false);
  });
  const vis5 = () => sk === 5 ? smooth(RSI.round(0) - .3, RSI.round(0) + .1, st) : 0;
  wire(judge5, nodeAt(UNI), '#d7646b', vis5);
  for (const k of [0, 1, 3]) wire(judge5, rawAt(UNI, k), '#4f9d69', vis5, false);
  wire(rule5, nodeAt(UNI), '#e2a73a', vis5);
  // each student's answer, wired to the column it was read from
  const colTop = () => map.localToWorld(va.set(colX(LIM), TOP + .08 + h[LIM * DEPTH + 5] * RISE, rowZ(5.5)));
  STUDENTS.forEach((who, w) => wire(ansA, colTop, w ? '#e2a73a' : '#d7646b', () => {
    if (sk !== 3 || turnOf(st) !== w) return 0;
    return smooth(TURN.back[1], TURN.back[1] + .3, st - TURN_AT[w]) * (w ? 1 : 1 - smooth(TURN_AT[1] - .5, TURN_AT[1] - .1, st));
  }));

  // ---------- fitting the camera to the window ----------
  function arrange() {
    lay = narrowQ.matches ? LAYOUT.narrow : LAYOUT.wide;
    IPAD_AT.set(...lay.ipad); base.position.set(...lay.map); base.rotation.y = lay.mapTurn; camera.fov = lay.fov;
  }
  // the iPad at rest and the map down, for measuring
  function rest() { ipad.position.copy(IPAD_AT); turn.position.set(0, 0, 0); turn.rotation.set(-.12, lay.turn, 0); map.position.y = 0; scene.updateMatrixWorld(); }
  const corners = (pts, [x0, x1], [y0, y1], [z0, z1], frame = base) => {
    for (const x of [x0, x1]) for (const y of [y0, y1]) for (const z of [z0, z1]) pts.push(frame.localToWorld(new THREE.Vector3(x, y, z)));
    return pts;
  };
  const ipadPts = pts => corners(pts, [-3.1, 3.1], [-2.24, 2.24], [-.08, .08], turn);
  const colPts = (pts, c0, c1) => corners(pts, [colX(c0) - .16, colX(c1) + .16], [0, TOP + .08 + RISE * .95], [-MD / 2 - .2, MD / 2 + .2]);
  const stackPts = pts => corners(pts, [-MW / 2 - .2, MW / 2 + .2], [0, Y_MAP + TOP + .75], [-MD / 2 - .2, MD / 2 + .2]);
  const FOCUS = {
    open: pts => colPts(ipadPts(pts), 0, C - 1),
    record: pts => colPts(ipadPts(pts), 0, lay === LAYOUT.wide ? 5 : C - 1),
    column: pts => colPts(pts, 0, 2),
    stack: stackPts,
    stack5: pts => corners(stackPts(pts), [colX(UNI) - .75, colX(TERM) + .75], [Y_MAP + 1.85, Y_MAP + 2.75], [.1, .3]),
    ask: pts => colPts(ipadPts(pts), 0, C - 1),
    days: pts => colPts(pts, 0, C - 1),
    near: pts => colPts(pts, 0, C - 1),
    field: pts => corners(pts, [-3.2 * PITCH_X, 3.2 * PITCH_X], [0, 1], [-2.6 * PITCH_Z, PITCH_Z]),
  };
  // the room the words leave in chapter k, in pixels: beside them on wide windows, below them on narrow ones
  function room(k) {
    const vw = innerWidth, vh = innerHeight, m = Math.max(14, Math.min(vw, vh) * .03), el = copies[k], r = el.getBoundingClientRect();
    const head = 66, foot = 78;          // the header above, the bar below
    const kind = el.dataset.room || (narrowQ.matches || el.dataset.side === 'center' ? 'below' : el.dataset.side === 'wide' ? (sideQ.matches ? 'right' : 'below') : 'right');
    if (kind === 'full') return {x0: 0, x1: vw, y0: 0, y1: vh};
    if (kind === 'right') return {x0: r.right + m * 1.5, x1: vw - m, y0: head, y1: vh - foot};
    return {x0: m, x1: vw - m, y0: Math.min(r.bottom + m, vh * .6), y1: vh - foot};
  }
  const fitCam = new THREE.PerspectiveCamera();
  function extent(pts, look, dir, dist) {
    fitCam.position.copy(look).addScaledVector(dir, dist); fitCam.lookAt(look); fitCam.updateMatrixWorld();
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    for (const p of pts) {
      va.copy(p).project(fitCam); const x = (va.x + 1) / 2 * innerWidth, y = (1 - va.y) / 2 * innerHeight;
      x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y);
    }
    return [x0, x1, y0, y1];
  }
  // where to put the camera, and how to shift its picture, so that the points fill the room seen from (az, el)
  function fit(pts, [az, el], r, zoom = 1, pad = [0, 0, 0, 0]) {
    if (narrowQ.matches) pad = pad.map(p => p * .5);       // a phone has little room to keep clear
    r = {x0: r.x0 + pad[0], x1: r.x1 - pad[1], y0: r.y0 + pad[2], y1: r.y1 - pad[3]};
    const look = new THREE.Box3().setFromPoints(pts).getCenter(new THREE.Vector3());
    const a = az * Math.PI / 180, e = el * Math.PI / 180, dir = new THREE.Vector3(Math.sin(a) * Math.cos(e), Math.sin(e), Math.cos(a) * Math.cos(e));
    const rw = Math.max(60, r.x1 - r.x0), rh = Math.max(60, r.y1 - r.y0);
    let dist = 150;
    for (let it = 0; it < 12; it++) {
      const [x0, x1, y0, y1] = extent(pts, look, dir, dist), s = Math.max((x1 - x0) / rw, (y1 - y0) / rh);
      if (Math.abs(s - 1) < .003) break;
      dist *= s;
    }
    dist *= zoom;
    const [x0, x1, y0, y1] = extent(pts, look, dir, dist);
    return {look, pos: look.clone().addScaledVector(dir, dist), off: [(r.x0 + r.x1 - x0 - x1) / 2 / innerWidth, (r.y0 + r.y1 - y0 - y1) / 2 / innerHeight]};
  }
  const fits = [];
  function fitAll() {
    arrange(); rest();
    fitCam.fov = lay.fov; fitCam.aspect = innerWidth / innerHeight; fitCam.updateProjectionMatrix();
    for (let k = 0; k <= LAST; k++) { const r = room(k); fits[k] = CAMS[k].map(c => fit(FOCUS[c.focus]([]), c.view, r, c.zoom, c.pad)); }
  }
  function shot(k, tk, out) {
    const cams = CAMS[k], f = fits[k];
    let i = 0; while (i + 1 < cams.length && cams[i + 1].t <= tk) i++;
    if (i + 1 >= cams.length) { out.pos.copy(f[i].pos); out.look.copy(f[i].look); out.off.set(f[i].off[0], f[i].off[1]); return out; }
    const b = cams[i + 1], u = clamp01((tk - cams[i].t) / (b.t - cams[i].t)), w = b.even ? u : u * u * (3 - 2 * u);
    out.pos.lerpVectors(f[i].pos, f[i + 1].pos, w); out.look.lerpVectors(f[i].look, f[i + 1].look, w);
    out.off.set(lerp(f[i].off[0], f[i + 1].off[0], w), lerp(f[i].off[1], f[i + 1].off[1], w));
    return out;
  }
  const sa = {pos: new THREE.Vector3(), look: new THREE.Vector3(), off: new THREE.Vector2()}, sb = {pos: new THREE.Vector3(), look: new THREE.Vector3(), off: new THREE.Vector2()};
  function aim(s) {
    // the cursor moves the camera a little, across the picture
    camera.position.copy(s.pos); camera.lookAt(s.look);
    const far = s.pos.distanceTo(s.look) / 15;
    camera.position.add(va.set(1, 0, 0).applyQuaternion(camera.quaternion).multiplyScalar(mouse.x * .55 * far))
      .add(vb.set(0, 1, 0).applyQuaternion(camera.quaternion).multiplyScalar(-mouse.y * .3 * far));
    camera.lookAt(s.look);
    camera.setViewOffset(innerWidth, innerHeight, -s.off.x * innerWidth, -s.off.y * innerHeight, innerWidth, innerHeight);
    camera.updateMatrixWorld();
  }

  // ---------- each chapter, as a function of its time ----------
  function pose(k, t, o) {
    for (const key of KEYS) o[key] = 0;
    const at = ([a, b]) => smooth(a, b, t);
    if (k === 0 || k === 3) { o.ipad = 1; o.names = 1; }
    else if (k === 1) {   // the iPad goes as the camera comes in on the column and its rows are named
      o.ipad = 1 - smooth(ROWS_AT - .5, ROWS_AT + .3, t); o.names = 1; o.iso = smooth(ROWS_AT, ROWS_AT + .6, t); o.dims = smooth(ROWS_AT + .3, ROWS_AT + .8, t);
    }
    else if (k === 2) {
      o.lift = at(GROW.lift); o.plate = at(GROW.plate); o.nodes = at(GROW.nodes); o.rel = at(GROW.rel); o.events = at(GROW.events);
      o.wires = at(GROW.wires); o.layers = at(GROW.names);
    }
    else if (k === 4) o.names = 1;
    else if (k === 5) {   // the layers are known by now: they come quickly
      o.lift = smooth(0, 1, t); o.plate = smooth(.1, .6, t); o.nodes = smooth(.2, .8, t); o.rel = smooth(.3, .9, t); o.events = smooth(.4, 1, t);
      o.wires = smooth(.5, 1.1, t); o.layers = smooth(.4, .9, t); o.loop = at(RSI.loop); o.uni = 1;
    }
    else { o.field = at(ALL.rise); o.veil = smooth(.2, 1, t); }
    return o;
  }
  function mapOf(k, t, out) {
    if (k === 0) return assign(out, YOU);
    if (k === 1) { assign(out, YOU); EVENTS.forEach((ev, i) => apply(out, LIM, ev.e, smooth(evT(i) + FLYT - .05, evT(i) + FLYT + .25, t))); return out; }
    if (k === 3) {      // the map turns into each student's, column by column
      for (let c = 0; c < C; c++) {
        const a = smooth(c * .03, c * .03 + .5, t), b = smooth(TURN_AT[1] + c * .03, TURN_AT[1] + c * .03 + .5, t);
        for (let j = c * 6; j < c * 6 + 6; j++) {
          out.H[j] = lerp(lerp(YOU_READ.H[j], LIN.H[j], a), ZHOU.H[j], b); out.S[j] = lerp(lerp(YOU_READ.S[j], LIN.S[j], a), ZHOU.S[j], b);
        }
      }
      return out;
    }
    if (k === 4) { assign(out, YOU_READ); const day = dayAt(t); for (let c = 0; c < C; c++) { const f = .26 + .74 * hold(c, day); for (let j = 0; j < 6; j++) out.H[c * 6 + j] *= f; } return out; }
    if (k === 5) { assign(out, YOU_READ); ROUNDS.forEach((r, i) => apply(out, r.c, r.e, smooth(roundDone(i) - .05, roundDone(i) + .3, t))); return out; }
    return assign(out, k === 2 ? YOU_READ : YOU_LATER);
  }
  const typed = (t, [a, b], text) => { const n = Math.round(clamp01((t - a) / (b - a)) * text.length); return text.slice(0, n) + (n > 0 && n < text.length ? '|' : ''); };
  const turnOf = t => t >= TURN_AT[1] ? 1 : 0;
  function readerAt(k, t) {
    if (k === 0) return {ask: typed(t, INTRO.type, ASK), ai: t >= INTRO.back[1] ? ANSWER : false};
    if (k === 1) return {ai: t >= evT(2), test: t >= evT(3), solved: t >= evT(4)};
    if (k === 3) { const w = turnOf(t), s = t - TURN_AT[w]; return {marks: false, ask: typed(s, TURN.type, ASK), ai: s >= TURN.back[1] ? STUDENTS[w].screen : false}; }
    return {ai: true, test: true, solved: true};
  }
  // lights in flight: u runs 0…1 while flying, 1…2 while the pins it lands on ripple
  const drops = [], span = (t, [a, b]) => (t - a) / (b - a);
  function dropsAt(k, t) {
    drops.length = 0;
    const go = (from, c, j, u, color, back = false) => drops.push({from, c, j, u, color, back});
    if (k === 0) { go('ask', LIM, 1, span(t, INTRO.out), BLUE); go('top', LIM, 1, span(t, INTRO.back), AMBER, true); }
    else if (k === 1) EVENTS.forEach((ev, i) => go(ev.from, LIM, ev.dim, (t - evT(i)) / FLYT, ev.color));
    else if (k === 3) TURN_AT.forEach((at, w) => { const s = t - at; go('ask', LIM, 1, span(s, TURN.out), BLUE); go('ask', LIM, 1, span(s, TURN.back), STUDENTS[w].color, true); });
    else if (k === 4) for (const d of REVIEWS.slice(1)) { const at = DAYS_AT[0] + d / DAYS * (DAYS_AT[1] - DAYS_AT[0]); go(null, LIM, 2, (t - at + .5) / .5, AMBER); }
    else if (k === 5) {
      for (let i = 0; i < 3; i++) go(methods[i].mesh.position, UNI, 1, (t - roundDone(i) + .5) / .5, i < 2 ? BLUE : AMBER);
      go(methods[2].mesh.position, TERM, 1, (t - RSI.use + .5) / .5, AMBER);
    }
  }
  function placeMethods(t, here) {
    // each explanation rises out of 一致收敛 and is tried (its light goes in); one the self-test says no to steps
    // aside, the one that works stays, then moves over to 逐项积分 and is used there
    methods.forEach((m, i) => {
      const R = RSI.round(i), a = smooth(R, R + .4, t) * here;
      m.mesh.visible = a > .01; if (!m.mesh.visible) return;
      const away = i < 2 ? smooth(R + 1.6, R + 2.0, t) : 0, over = i === 2 ? smooth(RSI.move[0], RSI.move[1], t) : 0;
      slot(UNI, A); if (over) A.lerp(slot(TERM, B), over);
      base.localToWorld(B.set(colX(UNI), Y_MAP + TOP + .6, -.25));
      m.mesh.position.lerpVectors(B, A, a);
      if (away) m.mesh.position.lerp(base.localToWorld(D.set(colX(UNI) - 1.45 + i * .3, Y_MAP + 1.95 - i * .08, -.8)), away);
      m.mesh.quaternion.copy(camera.quaternion);
      m.mesh.scale.setScalar(a * (1 - .38 * away)); m.mesh.material.opacity = 1 - .55 * away;
      const face = m.faces[t >= R + 1.4 ? 1 : 0]; if (m.mesh.material.map !== face) m.mesh.material.map = face;
    });
  }

  // ---------- the cursor over the map: the concept is named, the pins under it rise a little ----------
  const ray = new THREE.Raycaster(), hit = new THREE.Vector3(), ndc = new THREE.Vector2(), mouse = new THREE.Vector2(), ZERO = new THREE.Vector2();
  const mapTop = new THREE.Plane(new THREE.Vector3(0, 1, 0), -(TOP + .3) * 1.08);
  let pointer = false, onCanvas = false, touch = false, hoverCol = -1;
  addEventListener('pointermove', e => {
    touch = e.pointerType === 'touch'; onCanvas = e.target === canvas; pointer = true;
    ndc.set(e.clientX / innerWidth * 2 - 1, -(e.clientY / innerHeight) * 2 + 1);
    tip.style.left = e.clientX + 'px'; tip.style.top = e.clientY + 'px';
  });
  root.addEventListener('pointerleave', () => { pointer = false; });
  function hover(dt, allowed) {
    let over = false;
    if (allowed && pointer && onCanvas && !touch) {
      ray.setFromCamera(ndc, camera);
      if (ray.ray.intersectPlane(mapTop, hit)) { map.worldToLocal(hit); over = Math.abs(hit.x) < MW / 2 + .1 && Math.abs(hit.z) < MD / 2 + .1; }
    }
    const fade = Math.exp(-dt / 1.6);
    for (let i = 0; i < N; i++) {
      trace[i] *= fade;
      if (over) { const d = Math.hypot(X[i] - hit.x, Z[i] - hit.z); if (d < .7) trace[i] = Math.min(.5, trace[i] + (1 - d / .7) ** 2 * dt * 6); }
    }
    hoverCol = over ? Math.max(0, Math.min(C - 1, Math.round(hit.x / SP + (C - 1) / 2))) : -1;
    canvas.style.cursor = over ? 'crosshair' : '';
  }
  function describe(c) {
    let sum = 0, stuck = 0; for (let j = 0; j < 6; j++) { sum += now.H[c * 6 + j]; stuck = Math.max(stuck, now.S[c * 6 + j]); }
    return stuck > .45 ? '卡住了' : sum / 6 > .72 ? '熟' : sum / 6 > .45 ? '半熟' : '还生';
  }

  // ---------- each frame ----------
  let clock = 0, boot = 0, last = performance.now(), raf = 0, frozen = false, ready = false, drawn = false, shadersReady = false, shaderWarmup = null, slow = 0;
  let ch = 0, t = 0, prevK = 0, prevT = 0, x = 1, auto = !reduce, idle = 0, sk = 0, st = 0;
  const PA = {}, PB = {}, P = {}, now = clone(YOU), ma = clone(YOU), mb = clone(YOU), rise = {p: -3.2, v: 0};
  for (const key of KEYS) P[key] = 0;
  function step(dt) {
    clock += dt;
    if (!ready && pageReady && drawn && !loader) ready = true;     // the story starts as the loader goes
    if (ready) boot += dt;
    if (x < 1) x = Math.min(1, x + dt / MOVE);
    if (ready || ch) t += dt;               // the opening waits for the page to load
    const E = x * x * (3 - 2 * x), tk = Math.max(0, t), done = x >= 1 && t >= DUR[ch];
    if (auto && done) { idle += dt; if (idle > HOLD) { if (ch < LAST) goTo(ch + 1); else setAuto(false); } } else idle = 0;
    pose(prevK, prevT, PA); pose(ch, Math.max(0, t), PB);
    for (const key of KEYS) P[key] = lerp(PA[key], PB[key], E);
    // the chapter whose words and lights are shown: the one being left, until the camera is under way
    sk = x < .35 ? prevK : ch; st = x < .35 ? prevT : Math.max(0, t);
    mouse.lerp(pointer && !touch ? ndc : ZERO, 1 - Math.exp(-dt * 3));
    // the iPad rises into place at first, leans towards the cursor, and sinks into the paper when it is not needed
    rise.v += (120 * (0 - rise.p) - 14 * rise.v) * dt * smooth(.05, .25, boot); rise.p += rise.v * dt;
    const up = smooth(0, 1, P.ipad);
    ipad.position.copy(IPAD_AT); ipad.position.y -= (IPAD_AT.y + 4) * (1 - up); ipad.visible = up > .001;
    turn.position.y = rise.p + Math.sin(clock * .8) * .04;
    turn.rotation.set(-.12 - mouse.y * .04, lay.turn + mouse.x * .06, 0);
    map.position.y = Y_MAP * P.lift;        // the map lifts off what it is made of
    // localToWorld updates each queried branch; the renderer updates the full scene before drawing.
    shot(prevK, prevT, sa); shot(ch, Math.max(0, t), sb);
    sa.pos.lerp(sb.pos, E); sa.look.lerp(sb.look, E); sa.off.lerp(sb.off, E); aim(sa);
    const rk = E < .5 ? prevK : ch, rt = E < .5 ? prevT : Math.max(0, t);
    showReader(readerAt(rk, rt));
    mapOf(prevK, prevT, ma); mapOf(ch, Math.max(0, t), mb); mix(ma, mb, E, now);
    dropsAt(rk, rt);
    hover(dt, P.names > .6 && P.lift < .02 && P.field < .02);
    // pins follow the map (columns not in question step back), with a slow breath, the cursor's trace, and ripples
    for (let i = 0; i < N; i++) {
      const c = COL[i], j = c * 6 + DIM[i], grow = smooth(.1 + DIST[i] * .15, 1.4 + DIST[i] * .15, boot);
      let k = 1; if (c !== LIM) k -= .65 * P.iso; if (c !== UNI && c !== TERM) k -= .3 * P.loop;
      let target = now.H[j] * k * (i & 1 ? .95 : 1) * grow + trace[i] + .025 * Math.sin(X[i] * 1.6 + clock * 1.1) * Math.cos(Z[i] * 1.8 - clock * .8);
      for (const r of drops) if (!r.back && r.u >= 1 && r.u < 2) { const q = r.u - 1; target += .3 * (1 - q) * gauss(Math.hypot(X[i] - colX(r.c), Z[i] - rowZ(2 * r.j + .5)) - q * 1.4, .2); }
      v[i] += (62 * (Math.min(1.25, Math.max(0, target)) - h[i]) - 8.5 * v[i]) * dt; h[i] += v[i] * dt;
      P0.set(X[i], TOP - LEN / 2 - RAD + .08 + h[i] * RISE, Z[i]); pins.setMatrixAt(i, M.compose(P0, Q0, ONE));
      pins.setColorAt(i, pinColor(col, h[i], now.S[j] * grow));
    }
    pins.instanceMatrix.needsUpdate = true; pins.instanceColor.needsUpdate = true;
    layers(Math.max(0, t));
    placeMethods(ch === 5 ? Math.max(0, t) : prevT, ch === 5 ? E : prevK === 5 ? 1 - E : 0);
    let fi = 0;
    for (const r of drops) if (r.u > 0 && r.u < 1 && fi < flyers.length) fly(flyers[fi++], r);
    for (; fi < flyers.length; fi++) flyers[fi].g.visible = flyers[fi].trail.visible = false;
    placeField(P.field); placeBeacons(P.field);
    words(done);
  }
  function layers(tk) {
    kir.visible = P.plate > .002 || P.nodes > .002 || P.events > .002 || P.loop > .002;
    if (!kir.visible) return;
    glassMat.opacity = th.glassOpacity * P.plate; plate.visible = P.plate > .01;
    edgeMat.opacity = .9 * P.plate; rim.visible = rawRim.visible = P.plate > .01;
    const fc = P.uni > .5 ? UNI : LIM, top = map.position.y;
    nodes.forEach((m, c) => {
      const s = smooth(c / C * .5, c / C * .5 + .5, P.nodes), r = (c === fc ? .12 : .085) * s;
      m.scale.set(Math.max(1e-4, r), 1, Math.max(1e-4, r)); m.visible = s > .01;
      let sum = 0, stuck = 0; for (let j = 0; j < 6; j++) { sum += now.H[c * 6 + j]; stuck = Math.max(stuck, now.S[c * 6 + j]); }
      pinColor(m.material.color, sum / 6, stuck).multiplyScalar(th.glow);
      const stem = stems[c], len = Math.max(.001, top - (Y_KIR + .06)) * s, w = c === fc ? .012 : .004;
      stem.scale.set(w, len, w); stem.material = c === fc ? stemHot : stemMat; stem.visible = s > .01 && len > .01;
    });
    ring.position.copy(nodePos[fc]); ring.scale.setScalar(Math.max(1e-4, P.nodes)); ring.visible = P.nodes > .05;
    for (const m of rels) reveal(m, P.rel);
    RAW.forEach((r, i) => {
      const s = smooth(r.k / 8 * .5, r.k / 8 * .5 + .5, P.events);
      rawCore.setMatrixAt(i, M.compose(r.p, Q0, S.setScalar(.042 * s + 1e-5))); rawHalo[i].scale.setScalar(.26 * s); rawHalo[i].visible = s > .01;
    });
    rawCore.instanceMatrix.needsUpdate = true;
    for (const m of rawWires) reveal(m, P.wires);
    const ring5 = ch === 5 ? P.loop : smooth(.6, 1, P.loop);      // leaving, it goes before the camera passes it
    reveal(loop, ring5); for (const m of arrows) m.visible = ring5 > .95;
    // three lights going round, a lap a round
    const laps = (tk - RSI.round(0)) / 2.0, going = ch === 5 && x >= 1 && laps >= 0 && laps <= 3.05;
    runners.visible = going;
    if (going) {
      for (let j = 0, i = 0; j < RUN; j++) {
        const head = (laps + j / RUN) % 1;
        for (let k = 0; k < TAIL; k++, i++) runners.setMatrixAt(i, M.compose(loopCurve.getPointAt(((head - k * .006) % 1 + 1) % 1), Q0, S.setScalar((k ? .03 : .06) * (1 - k / TAIL) ** .7)));
      }
      runners.instanceMatrix.needsUpdate = true;
    }
  }
  const placed = [];
  function words(done) {
    // concept names along the map's front edge, leaving out any that would run into the one before
    const vis = P.names * smooth(.6, 1.4, boot) * (1 - smooth(0, .1, P.lift));
    placed.length = 0;
    for (const n of names) { project(map.localToWorld(va.set(colX(n.c), TOP * .5, MD / 2 + .22)), xy); n.x = xy[0]; n.y = xy[1]; placed.push(n); }
    placed.sort((a, b) => a.x - b.x);
    let right = -Infinity;
    for (const n of placed) {
      n.w = n.w || n.e.offsetWidth || 48;
      const free = n.x - n.w / 2 > right + 8; if (free) right = n.x + n.w / 2;
      n.e.style.transform = `translate(${n.x}px,${n.y}px) translate(-50%,0)`; n.e.style.opacity = free ? vis : 0;
      n.e.classList.toggle('hot', (sk === 1 || sk === 3) && n.c === LIM);
    }
    for (const d of dims) {
      d.e.style.opacity = P.dims; if (P.dims < .01) continue;
      project(map.localToWorld(va.set(colX(LIM) - SP * 1.1, TOP + .08 + h[LIM * DEPTH + 2 * d.j] * RISE * .5, rowZ(2 * d.j + .5))), xy);
      d.e.style.transform = `translate(${xy[0]}px,${xy[1]}px) translate(-100%,-50%)`;
    }
    const ly = [Y_MAP * P.lift + .45, Y_KIR, .02];
    layerTags.forEach((e, i) => {
      e.style.opacity = P.layers; if (P.layers < .01) return;
      project(base.localToWorld(va.set(MW / 2 + .32, ly[i], MD / 2)), xy); place(e, xy[0] + 10, xy[1], 0, .5);
    });
    veil.style.opacity = P.veil;
    // 0: the question and the answer, readable
    const talk = sk === 0 ? smooth(INTRO.type[0] - .3, INTRO.type[0], st) : 0;
    chat0.style.opacity = talk;
    if (talk > .01) {
      project(screen.localToWorld(vb.set(-2.89, 0, 0)), xy); const x0 = xy[0]; project(screen.localToWorld(vb.set(2.89, 0, 0)), xy);
      const cw = Math.round(Math.max(230, Math.min(340, (xy[0] - x0) * .82)));
      if (cw !== chat0._cw) { chat0._cw = cw; chat0.style.width = cw + 'px'; chat0._w = chat0._h = 0; }
      const q = typed(st, INTRO.type, ASK);
      if (chatQ.textContent !== q) { chatQ.textContent = q; chat0._h = 0; }
      const answered = st >= INTRO.back[1];
      if (chatA.classList.contains('on') !== answered) { chatA.classList.toggle('on', answered); chat0._h = 0; }
      project(spotWorld('ask', vb), xy); place(chat0, xy[0] + 36, xy[1] - 18, 1, 1);
    }
    // the tag that says the map is read first (in the opening, and in each student's turn)
    let look = 0, lookText = '';
    if (sk === 0) { look = smooth(INTRO.out[1], INTRO.out[1] + .4, st); lookText = '先看你的地图：上极限 · 卡在 ε 刻画'; }
    if (sk === 3) {
      const w = turnOf(st), s = st - TURN_AT[w];
      look = smooth(TURN.out[1], TURN.out[1] + .3, s) * (1 - smooth(TURN.write[1], TURN.write[1] + .4, s));
      lookText = narrowQ.matches ? '先读这一列' : `先读这一列：上极限 · ${STUDENTS[w].state}`;
    }
    lookTag.style.opacity = look;
    if (look > .01) {
      if (lookTag.textContent !== lookText) { lookTag.textContent = lookText; lookTag._w = 0; }
      project(map.localToWorld(va.set(colX(LIM), TOP + 1.3, rowZ(3))), xy); place(lookTag, xy[0], xy[1], .3, 1);
    }
    // 3: whose map it is, the question, and the answer written out for them
    whoTag.style.opacity = sk === 3 ? smooth(0, .4, st) : 0; answer.style.opacity = 0;
    if (sk === 3) {
      const w = turnOf(st), s = st - TURN_AT[w], who = STUDENTS[w];
      if (whoTag._who !== w) {
        whoTag._who = w; whoTag.innerHTML = `<i class="av">${who.name.slice(1)}</i>${who.name}的知识地图`; whoTag.className = 'map-tag who ' + who.cls; whoTag._w = whoTag._h = 0;
      }
      project(map.localToWorld(va.set(colX(13), TOP + 1.25, -MD / 2)), xy); place(whoTag, xy[0], xy[1], .5, 1);
      answer.style.opacity = smooth(.5, .9, s) * (w ? 1 : 1 - smooth(TURN_AT[1] - .5, TURN_AT[1] - .1, st));
      if (answer._who !== w) {
        answer._who = w; answer._w = 0;
        asker.innerHTML = `<i class="av">${who.name.slice(1)}</i><b>${who.name}</b><small>问</small>`; asker.className = 'asker ' + who.cls;
        bodies.forEach((b, i) => b.classList.toggle('on', i === w));
      }
      const q = typed(s, TURN.type, ASK); if (ansQ.textContent !== q) ansQ.textContent = q;
      ansA.classList.toggle('on', s >= TURN.back[1]);
      for (const el of bodies[w].querySelectorAll('[data-at]')) {
        const a = +el.dataset.at;
        if (el.dataset.text) {        // written out as it comes, a letter at a time
          const n = Math.round(clamp01((s - a) / (+el.dataset.to - a)) * el.dataset.text.length), text = el.dataset.text.slice(0, n);
          if (el.textContent !== text) el.textContent = text;
        } else el.classList.toggle('on', s >= a);
      }
    }
    asides[0].classList.toggle('on', sk === 3 && st >= TURN_AT[1] - .2);
    // 1: what was done, and what it changed
    evItems.forEach((li, i) => { li.classList.toggle('on', sk === 1 && st >= evT(i)); li.classList.toggle('done', sk === 1 && st >= evT(i) + FLYT); });
    rowsNote.classList.toggle('on', sk === 1 && st >= ROWS_AT);
    // 2: the judgments, one by one
    jcards.forEach((el, i) => el.classList.toggle('on', sk === 2 && st >= GROW.judge + i * .55));
    // 4: the days
    const day = dayAt(sk === 4 ? st : 0), dayText = String(Math.round(day));
    if (dayNum.textContent !== dayText) dayNum.textContent = dayText;
    curveNow.style.strokeDashoffset = curveLen * (1 - day / DAYS);
    curveDot.setAttribute('cx', 12 + day / DAYS * 276); curveDot.setAttribute('cy', 100 - hold(LIM, day) * 84);
    // 5: the steps of the loop, the judgment after each round, the rule as it is rewritten
    const steps = sk === 5 ? P.loop * smooth(RSI.round(0) - .4, RSI.round(0), st) : 0;
    stepTags.forEach((e, i) => {
      e.style.opacity = steps; if (steps < .01) return;
      if (i) { project(base.localToWorld(va.set(colX(UNI), .14, MD / 2 - .12)), xy); place(e, xy[0] + 14, xy[1] + 10, 0, 0); }
      else { project(slot(UNI, va), xy); place(e, xy[0] - 100, xy[1], 1, .5); }
    });
    if (sk === 5) {
      const r = [0, 1, 2].filter(i => st >= roundDone(i)).length;
      const stateText = ['卡着', '还卡着', '快解开了', '解开了'][r], evText = ['证据：疑问 1 条 · 还没测', '证据：自测 1/3（先讲定义）', '证据：自测 2/3（先举反例）', '证据：自测 3/3（先画图）'][r];
      if (judge5State.textContent !== stateText) judge5State.textContent = stateText;
      if (judge5Ev.textContent !== evText) judge5Ev.textContent = evText;
      const ranks = [[0, 1, 2], [2, 0, 1], [2, 0, 1], [2, 1, 0]][r];
      ruleItems.forEach((li, m) => {
        li.style.transform = `translateY(${ranks[m] * 100}%)`; li.classList.toggle('top', r === 3 && ranks[m] === 0);
        const score = m < r ? METHODS[m][2] : ''; if (li.lastChild.textContent !== score) li.lastChild.textContent = score;
      });
      rule5.classList.toggle('used', st >= RSI.use);
    }
    // 6: yours among everyone's, then the name
    youTag.style.opacity = sk === 6 ? smooth(.75, 1, fieldAt) : 0;
    if (sk === 6) { project(map.localToWorld(va.set(0, TOP + 1.2, 0)), xy); place(youTag, xy[0], xy[1], .5, 1); }
    copies[6].classList.toggle('end', sk === 6 && st >= ALL.end);
    // Measure each source once, before any SVG writes can invalidate layout again.
    wireRects.clear();
    for (const w of wires) {
      w.opacity = w.vis();
      if (w.opacity > .01 && !wireRects.has(w.from)) wireRects.set(w.from, w.from.getBoundingClientRect());
    }
    for (const w of wires) {
      const o = w.opacity, r = o > .01 ? wireRects.get(w.from) : null;
      if (!r || !r.width) { w.p.style.opacity = w.dot.style.opacity = 0; continue; }
      const sx = r.right + 3, sy = r.top + r.height / 2; project(w.to(), xy);
      w.p.setAttribute('d', `M${sx.toFixed(1)},${sy.toFixed(1)} C${(sx + 80).toFixed(1)},${sy.toFixed(1)} ${(xy[0] - 80).toFixed(1)},${xy[1].toFixed(1)} ${xy[0].toFixed(1)},${xy[1].toFixed(1)}`);
      w.dot.setAttribute('cx', xy[0].toFixed(1)); w.dot.setAttribute('cy', xy[1].toFixed(1)); w.p.style.opacity = w.dot.style.opacity = o;
    }
    // the hover tip
    if (hoverCol >= 0) { tipName.textContent = CONCEPTS[hoverCol]; tipState.textContent = describe(hoverCol); }
    tip.style.opacity = hoverCol >= 0 ? 1 : 0;
    // the chapter's words, and the bar: where we are, how far it has played, and the way on
    copies.forEach((el, i) => el.classList.toggle('on', i === sk));
    barBtns.forEach((b, i) => {
      b.classList.toggle('on', i === ch);
      const f = i === ch ? clamp01(t / DUR[ch]) : 0; if (b._f !== f) { b._f = f; b.firstElementChild.style.transform = `scaleX(${f})`; }
    });
    bar.classList.toggle('done', done && !auto); bar.classList.toggle('auto', auto);
    const nextText = ch === LAST ? '重新开始' : '继续'; if (nextLabel.textContent !== nextText) nextLabel.textContent = nextText;
    const playText = auto ? '暂停浏览' : '自动浏览';
    if (playLabel.textContent !== playText) {
      playLabel.textContent = playText;
      playButton.setAttribute('aria-label', playText);
      playButton.title = playText;
      playButton.setAttribute('aria-pressed', String(auto));
    }
  }

  // ---------- going through the story ----------
  function goTo(k) {
    k = Math.max(0, Math.min(LAST, k));
    if (k === ch && x >= 1) { t = 0; return; }          // the chapter on screen plays again
    prevK = ch; prevT = Math.min(Math.max(0, t), DUR[ch]); ch = k; idle = 0;
    if (reduce) { x = 1; t = DUR[k]; } else { x = 0; t = -MOVE * .55; }
    for (const el of [chat0, answer, lookTag, whoTag]) el._w = el._h = 0;
  }
  function navigate(k) { setAuto(false); goTo(k); }
  const go = dir => navigate(dir > 0 && ch === LAST ? 0 : ch + dir);
  function setAuto(on) { auto = on; idle = 0; if (on && ch === LAST && x >= 1 && t >= DUR[ch]) goTo(0); }
  $$('[data-go]').forEach(a => a.addEventListener('click', e => { e.preventDefault(); navigate(+a.dataset.go); }));
  barBtns.forEach((b, i) => b.addEventListener('click', () => navigate(i)));
  $('#bar .next').addEventListener('click', () => go(1));
  playButton.addEventListener('click', () => setAuto(!auto));
  // the wheel: a chapter for each flick, however long its tail
  let wheelLock = 0;
  addEventListener('wheel', e => {
    e.preventDefault();
    const n = performance.now(); if (Math.abs(e.deltaY) < 4) return;
    if (n < wheelLock) { wheelLock = Math.max(wheelLock, n + 200); return; }
    wheelLock = n + 1000; go(e.deltaY > 0 ? 1 : -1);
  }, {passive: false});
  let touchY = null;
  addEventListener('touchstart', e => { touchY = e.touches[0].clientY; }, {passive: true});
  addEventListener('touchend', e => { if (touchY == null) return; const dy = touchY - e.changedTouches[0].clientY; touchY = null; if (Math.abs(dy) > 40) go(dy > 0 ? 1 : -1); });
  addEventListener('touchmove', e => e.preventDefault(), {passive: false});
  addEventListener('keydown', e => {
    if (e.altKey || e.ctrlKey || e.metaKey || !e.target.closest || e.target.closest('input, textarea, select, [contenteditable]')) return;
    const space = e.key === ' ' && !e.target.closest('button, a');
    if (e.key === 'ArrowDown' || e.key === 'ArrowRight' || e.key === 'PageDown' || (space && !e.shiftKey)) { e.preventDefault(); go(1); }
    else if (e.key === 'ArrowUp' || e.key === 'ArrowLeft' || e.key === 'PageUp' || (space && e.shiftKey)) { e.preventDefault(); go(-1); }
    else if (e.key === 'Home') navigate(0); else if (e.key === 'End') navigate(LAST);
  });
  // the theme: the scene's materials and lights follow, and the choice is kept
  function setTheme(name) {
    theme = name; th = THEMES[name]; root.dataset.theme = name;
    try { localStorage.setItem('knotera-theme', name); } catch (e) { /* a private window keeps nothing */ }
    scene.background.set(th.bg); sky.intensity = th.sky; sun.intensity = th.sun; floor.material.opacity = th.shadow;
    bodyMat.color.set(th.body); bodyMat.envMapIntensity = th.env; screen.material.emissiveIntensity = th.screen;
    slabMat.color.set(th.slab); slabMat.envMapIntensity = th.env; pinMat.envMapIntensity = th.env;
    glassMat.color.set(th.glass); edgeMat.color.set(th.edge); stemMat.color.set(th.stem);
    for (const l of lights) l.m.color.copy(l.c).multiplyScalar(th.glow);
    for (const m of cardMats) m.color.set(th.card);
    colorRaw(); colorRunners(); colorField(); colorBeacons();
  }
  $('#theme').addEventListener('click', () => setTheme(theme === 'dark' ? 'light' : 'dark'));
  // 开始体验 opens the judges' demo (course-library-v2/docs/DEMO.md) in the light this page is in
  for (const a of document.querySelectorAll('a.cta')) a.addEventListener('click', () => { a.search = '?theme=' + theme; });

  function frame(time) {
    // a first frame stamped before mount must not run time backwards; a slow machine (down to 20 frames a second) keeps the story's pace
    const real = (time - last) / 1000, dt = Math.max(0, Math.min(.05, real)); last = time;
    if (!frozen && !document.hidden && (!shaderWarmup || shadersReady)) {
      step(dt); draw();
      if (!shaderWarmup) {
        // Compile hidden chapters while the opening loader is still visible. Dark mode renders
        // into the composer's linear buffer, so warm the same shader variants used during playback.
        const target = renderer.getRenderTarget();
        if (composer) renderer.setRenderTarget(composer.readBuffer);
        shaderWarmup = renderer.compileAsync(scene, camera);
        renderer.setRenderTarget(target);
        shaderWarmup.then(() => { shadersReady = true; }, error => {
          console.warn('Shader warm-up failed; falling back to on-demand compilation.', error);
          shadersReady = true;
        });
      }
      drawn = true;
      // on a slow machine, draw fewer pixels rather than drop frames
      slow = real > .03 && real < .5 ? slow + real : Math.max(0, slow - real * .5);
      if (slow > 1.5 && dpr > 1) { dpr = Math.max(1, dpr - .25); resizePixels(); slow = 0; }
    }
    // the loader stays until its mark has been written out (about two seconds after the page was asked for)
    if (drawn && shadersReady && loader && (reduce || performance.now() > 2100)) { loader.classList.add('gone'); const l = loader; setTimeout(() => l.remove(), 900); loader = null; }
    raf = requestAnimationFrame(frame);
  }
  const renderSize = new THREE.Vector2();
  function resizePixels() {
    renderer.getSize(renderSize);
    // setPixelRatio already resizes buffers. Do not allocate them a second time at the same size.
    if (renderer.getPixelRatio() !== dpr) {
      renderer.setPixelRatio(dpr);
      if (composer) composer.setPixelRatio(dpr);
    }
    if (renderSize.x !== innerWidth || renderSize.y !== innerHeight) {
      renderer.setSize(innerWidth, innerHeight, false);
      if (composer) composer.setSize(innerWidth, innerHeight);
    }
  }
  function resize() {
    resizePixels(); camera.aspect = innerWidth / innerHeight;
    fitAll();
    for (const el of [chat0, answer, lookTag, whoTag, youTag, ...layerTags, ...stepTags]) el._w = el._h = 0;
  }
  addEventListener('resize', resize); resize();
  if (document.fonts) document.fonts.ready.then(resize);
  // a chapter can be opened directly: knotera.cn/#3
  const start = +(/^#(\d)$/.exec(location.hash) || [])[1];
  if (start > 0 && start <= LAST) { ch = prevK = start; t = 0; }
  if (reduce) t = DUR[ch];                         // without motion, the chapter is shown as it ends
  raf = requestAnimationFrame(frame);
  return {
    // for stills: chapter k at second tk of its play, the springs given `settle` seconds to come to rest; then hold
    show(k, tk, settle = 2.5) {
      frozen = true; ready = true; ch = prevK = k; x = 1; boot = Math.max(boot, 3);
      for (let i = 0, n = Math.round(settle * 60); i < n; i++) { t = tk; step(1 / 60); }
      t = tk; step(0); draw(); drawn = true;
      if (loader) { loader.remove(); loader = null; }
    },
    // for tests: run the story on by `seconds` at 60 Hz, drawing only at the end
    tick(seconds) { frozen = true; ready = true; for (let i = 0, n = Math.round(seconds * 60); i < n; i++) step(1 / 60); draw(); },
    go, goTo, setTheme, setAuto,
    resume() { frozen = false; last = performance.now(); },
    state: () => ({ch, t, x, auto, theme, dpr}),
    stop() { cancelAnimationFrame(raf); renderer.dispose(); },
  };
}
