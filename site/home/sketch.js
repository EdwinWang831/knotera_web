// Stills for the next version of knotera.cn's home page, to agree on its direction before it is built.
//   kir, kir-dark      the knowledge map lifted off what it is made of. Below it, KIR on a glass plate: a node per
//                      concept, lines between related concepts, and judgments about the reader, each wired down to the
//                      interactions it rests on, which lie on the paper along time (front: today). Dark: as an X-ray.
//   split              one question, two students: two maps side by side, each answering in its own way
//   rsi                the loop that teaches, tests, records and rewrites a rule, running through those layers
//   field, field-dark  everyone's maps, each learning on its own, all at once
import * as THREE from 'three';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { CONCEPTS, C, DEPTH, SP, RISE, LEN, RAD, TOP, MW, MD, KNOWN, LIM, UNI, PITCH_X, PITCH_Z, PAPER, PIN, AMBER, PINK, BLUE, GREEN,
  Y_MAP, Y_KIR, nodeZ, RELATED, KIND, smooth, hash, reader, apply, clone, YOU_READ, LIN, ZHOU, ROUNDS, YOU_LATER, roundedRect,
  haloTexture, UI, SERIF, rr, METHODS, methodFace, canvasTexture, face, plot, para } from './story.js';

const NIGHT = 0x272320, DUST = new THREE.Color(0xb3a796), DIM = new THREE.Color(0x3c4157);
const colX = c => (c - (C - 1) / 2) * SP, rowZ = d => ((DEPTH - 1) / 2 - d) * SP;
const pinColor = (out, h, stuck) => out.copy(PIN).lerp(AMBER, smooth(.3, 1, h) * .85).lerp(PINK, Math.min(1, stuck * 1.2));
const nightColor = (out, h, stuck) => out.copy(DIM).lerp(AMBER, smooth(.3, 1, h) * .9).lerp(PINK, Math.min(1, stuck * 1.2));

const COPY = {
  kir: ['02 · KIR 知识中间层', '每根针，都说得出来由。', '地图下面是 KIR：知识点、它们之间的关系，以及关于你的每一条判断——都带着证据、时间和有效期，一直连到你哪一次划线、哪一次答题。'],
  split: ['03 · 对症下药', '同一个问题，每个人得到的回答都不一样。', 'AI 先读各自的知识地图：卡住的，从反例和图讲起；已经会了的，直接给证明和自测。'],
  rsi: ['05 · RSI 递归自改进', '它在学怎么教你。', '讲一次、测一次、记一笔、改一条规则——每转一圈，讲法就更合你一点。规则也存进 KIR，下次直接用。'],
  field: ['06 · 每个人', '每个人的 knotera，都在为自己进化。', '一张张地图，各自在学怎么教它的主人。'],
};
const CHAPTER = {kir: 2, split: 3, rsi: 5, field: 6};

// ---------- card faces ----------
function judgmentFace(ctx, [dim, value, evidence, when, color]) {
  ctx.fillStyle = '#fffdf9'; ctx.fillRect(0, 0, 520, 300);
  ctx.fillStyle = color; rr(ctx, 30, 34, 9, 232, 4.5); ctx.fill();
  ctx.textBaseline = 'alphabetic';
  ctx.fillStyle = '#8a7f72'; ctx.font = `500 25px ${UI}`; ctx.fillText('判断 · ' + dim, 62, 74);
  ctx.fillStyle = '#211c18'; ctx.font = `600 54px ${SERIF}`; ctx.fillText(value, 62, 146);
  ctx.fillStyle = '#4a423b'; ctx.font = `400 25px ${UI}`; ctx.fillText('证据：' + evidence, 62, 204);
  ctx.fillStyle = '#8a7f72'; ctx.fillText(when, 62, 248);
}
function questionFace(ctx, dark) {   // dark ink on the paper; on the night page, the other way round
  ctx.fillStyle = dark ? '#efe9df' : '#211c18'; ctx.fillRect(0, 0, 900, 200);
  ctx.fillStyle = dark ? 'rgba(20,17,14,.1)' : 'rgba(246,242,234,.16)'; rr(ctx, 44, 66, 184, 68, 34); ctx.fill();
  ctx.fillStyle = dark ? '#14110e' : '#f6f2ea'; ctx.font = `500 30px ${UI}`; ctx.textBaseline = 'middle'; ctx.fillText('两人同问', 76, 101);
  ctx.font = `600 54px ${SERIF}`; ctx.fillText('上极限为什么一定存在？', 258, 103);
}
// the answer each student gets, in type big enough to read from across the scene (600 × 780)
function answerLin(ctx) {
  face(ctx, '给小林 · 先举反例', ['#b8434c', 'rgba(215,100,107,.12)'], '先看 aₙ = (−1)ⁿ');
  plot(ctx, n => (-1) ** n, {lo: -1.7, hi: 1.7, levels: [[1, '上极限 1', '#d18a14'], [-1, '下极限 −1', '#8a7f72']]});
  para(ctx, '它没有极限，可上极限照样存在：等于 1。', 44, 560, 512, {size: 34, lh: 50, color: '#211c18'});
  ctx.fillStyle = 'rgba(215,100,107,.12)'; rr(ctx, 44, 676, 300, 54, 27); ctx.fill();
  ctx.fillStyle = '#b8434c'; ctx.font = `500 26px ${UI}`; ctx.textBaseline = 'middle'; ctx.fillText('下一张：把 βₖ 画出来', 70, 703);
}
function answerZhou(ctx) {
  face(ctx, '给小周 · 直接证明', ['#2a3d82', 'rgba(59,91,214,.1)'], '三步');
  [['①', 'βₖ = sup{ aₙ : n ≥ k }'], ['②', 'k 变大，βₖ 单调减少'], ['③', '单调数列必有极限']].forEach(([n, t], i) => {
    ctx.fillStyle = '#3b5bd6'; ctx.font = `600 34px ${UI}`; ctx.textBaseline = 'alphabetic'; ctx.fillText(n, 44, 280 + i * 104);
    para(ctx, t, 96, 280 + i * 104, 470, {size: 34, color: '#211c18'});
  });
  para(ctx, '所以上极限一定存在。', 44, 600, 512, {size: 34, color: '#211c18', weight: 600});
  ctx.fillStyle = 'rgba(226,167,58,.18)'; rr(ctx, 44, 676, 280, 54, 27); ctx.fill();
  ctx.fillStyle = '#8a5a0c'; ctx.font = `500 26px ${UI}`; ctx.textBaseline = 'middle'; ctx.fillText('下一张：30 秒自测', 70, 703);
}
function ruleFace(ctx) {
  ctx.fillStyle = '#fffdf9'; ctx.fillRect(0, 0, 560, 380);
  ctx.textBaseline = 'alphabetic';
  ctx.fillStyle = '#8a7f72'; ctx.font = `500 25px ${UI}`; ctx.fillText('规则 · 给你讲「一致收敛」这类概念', 40, 66);
  [['1', '先画图', '↑', '#8a5a0c', 'rgba(226,167,58,.22)'], ['2', '先举反例', '', '#211c18', 'rgba(33,28,24,.05)'], ['3', '先讲定义', '↓', '#8a7f72', 'rgba(33,28,24,.05)']]
    .forEach(([n, t, arrow, fg, bg], i) => {
      const y = 96 + i * 78;
      ctx.fillStyle = bg; rr(ctx, 36, y, 488, 64, 16); ctx.fill();
      ctx.fillStyle = fg; ctx.font = `600 30px ${UI}`; ctx.fillText(n, 60, y + 43);
      ctx.font = `${i ? 400 : 600} 32px ${UI}`; ctx.fillText(t, 104, y + 44);
      ctx.font = `600 32px ${UI}`; ctx.fillText(arrow, 476, y + 44);
    });
  ctx.fillStyle = '#8a7f72'; ctx.font = `400 23px ${UI}`; ctx.fillText('存在 KIR 里，下次直接用', 40, 352);
}

export function still(canvas, name) {
  const dark = name.endsWith('-dark'), kind = name.replace('-dark', '');
  document.body.classList.toggle('dark', dark);
  // the words of the screen, and where the chapter is in the story
  const [num, head, text] = COPY[kind], copy = document.querySelector('.copy');
  copy.querySelector('.num').textContent = num; copy.querySelector('h2').textContent = head; copy.querySelector('p').textContent = text;
  copy.className = 'copy ' + (kind === 'field' ? 'center' : kind === 'split' ? 'top' : 'left');
  document.querySelectorAll('.bar li').forEach((li, i) => { li.classList.toggle('on', i === CHAPTER[kind]); li.classList.toggle('done', i < CHAPTER[kind]); });
  document.querySelector('#veil').style.opacity = kind === 'field' ? 1 : 0;

  // ---------- the stage ----------
  const renderer = new THREE.WebGLRenderer({canvas, antialias: true});
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2)); renderer.setSize(innerWidth, innerHeight, false);
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.VSMShadowMap;
  const scene = new THREE.Scene(); scene.background = new THREE.Color(dark ? NIGHT : PAPER);
  scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), .04).texture;
  scene.add(new THREE.HemisphereLight(0xffffff, 0xd9d0c2, dark ? .2 : .5));
  const sun = new THREE.DirectionalLight(0xfff4e6, dark ? .9 : 2.0); sun.position.set(-5, 10, 7).normalize().multiplyScalar(60); sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048); sun.shadow.radius = 8; sun.shadow.blurSamples = 12; sun.shadow.bias = -.0006; sun.shadow.normalBias = .02;
  const ext = kind === 'field' ? 52 : 12;
  Object.assign(sun.shadow.camera, {left: -ext, right: ext, top: ext, bottom: -ext, near: 10, far: 120}); scene.add(sun);
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(400, 400), new THREE.ShadowMaterial({opacity: dark ? .35 : .11}));
  floor.rotation.x = -Math.PI / 2; floor.receiveShadow = true; scene.add(floor);
  const camera = new THREE.PerspectiveCamera(30, innerWidth / innerHeight, .1, 400);
  const vw = innerWidth, vh = innerHeight;
  // the point under screen position (x, y) on the plane through ref that faces the camera
  const toWorld = (x, y, ref) => {
    const p = new THREE.Vector3(x / vw * 2 - 1, -(y / vh) * 2 + 1, .5).unproject(camera), d = p.sub(camera.position).normalize();
    const n = camera.getWorldDirection(new THREE.Vector3()), t = ref.clone().sub(camera.position).dot(n) / d.dot(n);
    return camera.position.clone().addScaledVector(d, t);
  };
  const HALO = haloTexture(), glow = c => dark ? c.clone().multiplyScalar(2.4) : c;   // in the dark, lights are bright enough to bloom
  const mats = {
    slab: new THREE.MeshStandardMaterial({color: dark ? 0x26221d : 0xe5dfd4, roughness: .85}),
    pin: new THREE.MeshPhysicalMaterial({roughness: .28, clearcoat: .8, clearcoatRoughness: .15, envMapIntensity: dark ? .45 : 1}),
    glass: new THREE.MeshPhysicalMaterial({color: dark ? 0x8ea2ff : 0xe6ebff, transparent: true, opacity: dark ? .1 : .5, roughness: .2, depthWrite: false}),
    edge: new THREE.LineBasicMaterial({color: dark ? 0x7c8bd0 : 0x8f9ac8, transparent: true, opacity: .9}),
  };
  const slabGeo = new RoundedBoxGeometry(MW + .4, TOP, MD + .4, 4, .06), capsule = new THREE.CapsuleGeometry(RAD, LEN, 3, 12), ball = new THREE.SphereGeometry(1, 16, 12);

  // ---------- parts ----------
  function board(profile) {
    const g = new THREE.Group(), N = C * DEPTH, M = new THREE.Matrix4(), col = new THREE.Color(), tops = new Float32Array(C);
    const slab = new THREE.Mesh(slabGeo, mats.slab); slab.position.y = TOP / 2; slab.castShadow = slab.receiveShadow = true; g.add(slab);
    const pins = new THREE.InstancedMesh(capsule, mats.pin, N); pins.castShadow = pins.receiveShadow = !dark;
    for (let c = 0, i = 0; c < C; c++) for (let d = 0; d < DEPTH; d++, i++) {
      const j = c * 6 + (d >> 1), h = profile.H[j] * (d & 1 ? .95 : 1);
      tops[c] = Math.max(tops[c], TOP + .08 + h * RISE);
      pins.setMatrixAt(i, M.makeTranslation(colX(c), TOP - LEN / 2 - RAD + .08 + h * RISE, rowZ(d)));
      pins.setColorAt(i, (dark ? nightColor : pinColor)(col, h, profile.S[j]));
    }
    g.add(pins); g.userData.top = c => tops[c];
    return g;
  }
  const basic = (color, opacity = 1) => new THREE.MeshBasicMaterial({color: glow(color), transparent: opacity < 1, opacity, toneMapped: false, depthWrite: opacity >= 1});
  const tube = (curve, r, color, opacity = 1, seg = 40) => new THREE.Mesh(new THREE.TubeGeometry(curve, seg, r, 6, !!curve.closed), basic(color, opacity));
  const line = (a, b, r, color, opacity) => tube(new THREE.LineCurve3(a, b), r, color, opacity, 1);
  const arc = (a, b, lift, r, color, opacity) => { const m = a.clone().add(b).multiplyScalar(.5); m.y += lift; return tube(new THREE.QuadraticBezierCurve3(a, m, b), r, color, opacity, 20); };
  function orb(pos, color, size = .055, halo = .42) {
    const g = new THREE.Group(); g.position.copy(pos);
    const core = new THREE.Mesh(ball, basic(color)); core.scale.setScalar(size); g.add(core);
    const s = new THREE.Sprite(new THREE.SpriteMaterial({map: HALO, color: glow(color), depthWrite: false, toneMapped: false})); s.scale.setScalar(halo); g.add(s);
    return g;
  }
  // a light at t along a curve, with a tapering streak behind it
  function runner(curve, t, color, len = .1) {
    const g = new THREE.Group(), n = 28, trail = new THREE.InstancedMesh(ball, basic(color), n), M = new THREE.Matrix4(), q = new THREE.Quaternion(), s = new THREE.Vector3();
    for (let k = 0; k < n; k++) trail.setMatrixAt(k, M.compose(curve.getPointAt(((t - k * len / n) % 1 + 1) % 1), q, s.setScalar(.032 * (1 - k / n) ** .7)));
    g.add(trail, orb(curve.getPointAt(t), color, .06, .5));
    return g;
  }
  function arrowhead(curve, t, color) {
    const m = new THREE.Mesh(new THREE.ConeGeometry(.055, .16, 16), basic(color));
    m.position.copy(curve.getPointAt(t)); m.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), curve.getTangentAt(t));
    return m;
  }
  function card(draw, pw, ph, w, r = .06) {   // dimmed in the dark, so that only the lights bloom
    const m = new THREE.Mesh(roundedRect(w, w * ph / pw, r), new THREE.MeshBasicMaterial({map: canvasTexture(pw, ph, draw, renderer), color: dark ? 0xcbc4b9 : 0xffffff, toneMapped: false, side: THREE.DoubleSide}));
    m.castShadow = true; m.userData.size = [w, w * ph / pw]; return m;
  }
  const corners = (p, [dx, dy, dz], out) => { for (const sx of [-1, 1]) for (const sy of [-1, 1]) for (const sz of [-1, 1]) out.push(p.clone().add(new THREE.Vector3(sx * dx, sy * dy, sz * dz))); return out; };
  const billboards = [], tags = [];
  const tag = (html, cls, at, ax = .5, ay = 1, dx = 0, dy = 0) => tags.push({html, cls, at: at.clone(), ax, ay, dx, dy});

  // ---------- the stack: the map, KIR below it, the raw interactions on the paper ----------
  function stack(profile, focus, {judge, loop}) {
    const pts = [];
    const map = board(profile); map.position.y = Y_MAP; scene.add(map);
    corners(new THREE.Vector3(0, Y_MAP + .8, 0), [MW / 2 + .2, .8, MD / 2 + .2], pts);
    corners(new THREE.Vector3(0, 0, 0), [MW / 2 + .2, .05, MD / 2 + .2], pts);
    // KIR: a node per concept on glass, lines between related ones, and a line up to each concept's column
    const plateGeo = new RoundedBoxGeometry(MW + .4, .05, MD + .4, 2, .02);
    const plate = new THREE.Mesh(plateGeo, mats.glass); plate.position.y = Y_KIR; plate.renderOrder = 2; scene.add(plate);
    const rim = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(MW + .4, .05, MD + .4)), mats.edge); rim.position.y = Y_KIR; scene.add(rim);
    const raw = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(MW + .4, .001, MD + .4)), mats.edge); raw.position.y = .004; scene.add(raw);
    const nodes = CONCEPTS.map((_, c) => new THREE.Vector3(colX(c), Y_KIR + .045, nodeZ(c)));
    const col = new THREE.Color();
    nodes.forEach((p, c) => {
      const known = profile.H.slice(c * 6, c * 6 + 6).reduce((a, b) => a + b) / 6, stuck = Math.max(...profile.S.slice(c * 6, c * 6 + 6));
      const r = c === focus ? .12 : .085, disc = new THREE.Mesh(new THREE.CylinderGeometry(r, r, .035, 28), basic((dark ? nightColor : pinColor)(col, known, stuck).clone()));
      disc.position.copy(p); scene.add(disc);
      if (c === focus) { const ring = new THREE.Mesh(new THREE.TorusGeometry(.19, .009, 8, 48), basic(AMBER)); ring.rotation.x = Math.PI / 2; ring.position.copy(p); scene.add(ring); }
      scene.add(line(p.clone().setY(Y_KIR + .06), p.clone().setY(Y_MAP), c === focus ? .012 : .004, c === focus ? AMBER : dark ? DIM : DUST, c === focus ? 1 : .55));
    });
    for (const [a, b] of RELATED) scene.add(arc(nodes[a], nodes[b], .2, .008, dark ? new THREE.Color(0x6f80d8) : new THREE.Color(0x7d8fe0), .9));
    // the raw layer: what the reader did with each concept, along time (front: today), wired up to its concept
    const events = [];   // also used by the cards wired in after framing
    for (let c = 0; c < C; c++) {
      const kinds = c === focus ? (focus === LIM ? ['mark', 'test', 'ask', 'doubt', 'mark', 'mark'] : ['test', 'test', 'ask', 'test', 'doubt'])
        : Array.from({length: 1 + Math.floor(hash(c, 3, 9) * 3.4)}, (_, k) => ['mark', 'mark', 'doubt', 'ask', 'test'][Math.floor(hash(c, k, 11) * 5)]);
      kinds.forEach((kd, k) => {
        const p = new THREE.Vector3(colX(c) + (hash(c, k, 4) - .5) * .1, .06, MD / 2 - .16 - k / Math.max(1, kinds.length - 1) * (MD - .5));
        scene.add(orb(p, KIND[kd], .042, .26));
        if (c !== focus || !judge) scene.add(line(p, nodes[c], .003, KIND[kd], c === focus ? .9 : dark ? .55 : .4));
        events.push({c, k, kd, p});
      });
    }
    // layer names, on the right
    const right = MW / 2 + .32;
    tag('<b>知识地图</b>你看到的', 'layer', new THREE.Vector3(right, Y_MAP + .35, MD / 2), 0, .5, 10);
    tag('<b>KIR 知识中间层</b>知识点 · 关系 · 关于你的判断', 'layer kir', new THREE.Vector3(right, Y_KIR, MD / 2), 0, .5, 10);
    tag('<b>原始交互</b>每一次划线、提问、自测', 'layer', new THREE.Vector3(right, .02, MD / 2), 0, .5, 10);
    let path = null;
    if (loop) {
      // RSI: teach, test, record and rewrite, round again, through the layers at the focused column
      const x = colX(focus), z0 = nodeZ(focus);
      const teach = card(ctx => methodFace(ctx, METHODS[2], true), 500, 312, 1.3);
      teach.position.set(x, Y_MAP + 2.3, .2); scene.add(teach); billboards.push(teach); corners(teach.position, [.68, .44, .1], pts);
      path = new THREE.CatmullRomCurve3([
        new THREE.Vector3(x, Y_MAP + 1.62, .3), new THREE.Vector3(x, Y_MAP + .9, 2.2), new THREE.Vector3(x, 1.1, 2.35),
        new THREE.Vector3(x, .14, MD / 2 - .12), new THREE.Vector3(x, Y_KIR - .35, .7), new THREE.Vector3(x, Y_KIR + .12, z0),
        new THREE.Vector3(x, Y_KIR + .55, -1.4), new THREE.Vector3(x, Y_MAP + .9, -2.25), new THREE.Vector3(x, Y_MAP + 1.62, -.9)], true, 'centripetal');
      scene.add(tube(path, .017, AMBER, .9, 220));
      for (const t of [.05, .3, .55, .8]) scene.add(runner(path, t, t > .25 && t < .6 ? GREEN : t < .25 ? AMBER : BLUE, .07));
      for (const t of [.15, .4, .66, .9]) scene.add(arrowhead(path, t, AMBER));
      path.getPoints(80).forEach(p => pts.push(p));
      tag('① 讲 · 换一种讲法', 'step', teach.position.clone().add(new THREE.Vector3(-.7, 0, 0)), 1, .5, -12);
      tag('② 测 · 做一道自测：3/3', 'step', new THREE.Vector3(x, .14, MD / 2 - .12), 0, 0, 14, 8);
    } else {
      tag('上极限', 'hot', new THREE.Vector3(colX(focus), Y_MAP + 1.42, -MD / 2), .5, 1);
    }
    // cards about the focused concept, in the column under the words, wired into the stack (laid out once framed)
    const after = () => {
      const r = copy.getBoundingClientRect(), xr = r.right + 8, ref = new THREE.Vector3(-MW / 2 - .2, Y_KIR + .5, MD / 2);
      const cards = judge ? [
        {html: '<small>判断 · 掌握</small><b>会用</b><span>证据：划线 ×2 · 自测答对</span><em>10/27 · 3 天后复查</em>', c: '#e2a73a', ev: [1, 4, 5]},
        {html: '<small>判断 · 卡点</small><b>ε 刻画 · 已解开</b><span>证据：疑问 1 条 · 弄懂了</span><em>10/27</em>', c: '#d7646b', ev: [3, 0]},
        {html: '<small>判断 · 讲法</small><b>反例最有效</b><span>证据：问 AI 1 次</span><em>10/26</em>', c: '#3b5bd6', ev: [2]},
      ] : [
        {html: '<small>③ 记 · 判断更新</small><b>一致收敛：快解开了</b><span>证据：自测 3/3 · 刚刚</span>', c: '#d7646b', ev: []},
        {html: '<small>④ 改 · 规则（存在 KIR 里）</small><b>给你讲这类概念</b><ol><li class="up">先画图<i>↑</i></li><li>先举反例</li><li class="down">先讲定义<i>↓</i></li></ol>', c: '#e2a73a', ev: []},
      ];
      // judgments start under the words; the loop's cards sit level with the KIR plate, so their wires stay in view
      let y = r.bottom + 34;
      if (!judge) { const v = nodes[focus].clone().project(camera); y = Math.max(y, (1 - v.y) / 2 * vh - 150); }
      for (const cd of cards) {
        const el = document.createElement('div'); el.className = 'jcard'; el.style.setProperty('--c', cd.c); el.innerHTML = cd.html;
        document.querySelector('#labels').appendChild(el);
        const h = el.offsetHeight; el.style.transform = `translate(${xr - el.offsetWidth}px,${y}px)`;
        const out = toWorld(xr + 4, y + h / 2, ref), color = new THREE.Color(cd.c);
        scene.add(orb(out, color, .03, .16));
        scene.add(arc(out, nodes[focus], .25, .007, color, 1));
        for (const k of cd.ev) { const e = events.find(e => e.c === focus && e.k === k); if (e) scene.add(line(out, e.p, .0045, KIND[e.kd], .85)); }
        y += h + 16;
      }
      if (judge) {
        tag('今天', 'axis', new THREE.Vector3(-MW / 2 - .25, 0, MD / 2 - .1), 1, .5, -6);
        tag('4 周前', 'axis', new THREE.Vector3(-MW / 2 - .25, 0, -MD / 2 + .1), 1, .5, -6);
      }
    };
    return {pts, after};
  }

  // ---------- one question, two maps ----------
  function split() {
    const pts = [], gap = 3.3;
    const people = [['小林', LIN, -gap, '上极限 · 卡在 ε 刻画', 'stuck', answerLin, PINK], ['小周', ZHOU, gap, '上极限 · 已经会用', 'known', answerZhou, AMBER]];
    const q = card(ctx => questionFace(ctx, dark), 900, 200, 2.7, .1); q.position.set(0, 5.6, -1.2); scene.add(q); billboards.push(q); corners(q.position, [1.35, .3, .1], pts);
    for (const [who, profile, x, state, cls, answer, color] of people) {
      const b = board(profile); b.position.x = x; scene.add(b);
      corners(new THREE.Vector3(x, .7, 0), [MW / 2 + .2, .7, MD / 2 + .2], pts);
      // the column the question is about, outlined, its top lit
      const top = b.userData.top(LIM), cx = x + colX(LIM), hw = SP * .62, hd = MD / 2 + .06;
      const box = [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([sx, sz]) => [new THREE.Vector3(cx + sx * hw, TOP, sz * hd), new THREE.Vector3(cx + sx * hw, top + .04, sz * hd)]);
      box.forEach(([lo, hi], i) => { const [lo2, hi2] = box[(i + 1) % 4]; scene.add(line(lo, hi, .008, color, .9), line(hi, hi2, .008, color, .9), line(lo, lo2, .008, color, .9)); });
      // the question goes into that column first; what comes back up is this student's answer
      const into = new THREE.Vector3(cx, top + .06, -.4), from = new THREE.Vector3(x * .14, 5.3, -1.2);
      const m1 = from.clone().add(into).multiplyScalar(.5); m1.y += .8;
      const go = new THREE.QuadraticBezierCurve3(from, m1, into);
      scene.add(tube(go, .011, BLUE, .65, 40), runner(go, .93, BLUE, .22), orb(into, BLUE, .05, .55));
      const a = card(answer, 600, 780, 2.25, .1); a.position.set(x + .55, 3.15, -1.0); scene.add(a); billboards.push(a); corners(a.position, [1.13, 1.47, .1], pts);
      const back = new THREE.QuadraticBezierCurve3(into.clone().add(new THREE.Vector3(.02, .03, .02)), new THREE.Vector3(cx - .1, 2.4, -.6), new THREE.Vector3(x + .55 - 1.12, 2.05, -1.0));
      scene.add(tube(back, .011, color, .9, 30), runner(back, .82, color, .2));
      tag(state, 'state ' + cls, new THREE.Vector3(cx, 0, MD / 2 + .2), .5, 0, 0, 12);
      tag(`<b>${who}</b>的知识地图`, 'who', new THREE.Vector3(x + .9, 0, MD / 2 + .2), .5, 0, 0, 12);
    }
    tag('① 先读地图', 'step', new THREE.Vector3(-gap * .55, 4.75, -1.2), .5, 1);
    tag('② 再决定怎么讲', 'step', new THREE.Vector3(gap * .55, 4.75, -1.2), .5, 1);
    return {pts};
  }

  // ---------- everyone's maps, each learning ----------
  function field() {
    const pts = [], N = C * DEPTH, plots = [];
    const mine = board(YOU_LATER); scene.add(mine);
    for (let gx = -6; gx <= 6; gx++) for (let gz = -4; gz <= 4; gz++) if (gx || gz) plots.push({x: gx * PITCH_X, z: gz * PITCH_Z});
    const pins = new THREE.InstancedMesh(new THREE.CapsuleGeometry(RAD, LEN, 1, 6), mats.pin, plots.length * N), slabs = new THREE.InstancedMesh(slabGeo, mats.slab, plots.length);
    slabs.castShadow = slabs.receiveShadow = true;
    const M = new THREE.Matrix4(), col = new THREE.Color();
    plots.forEach((s, k) => {
      const f = .3 + hash(k, 1, 5) * .5, ph = hash(k, 2, 5) * 6.3, lift = .55 + hash(k, 6, 5) * .45;
      const known = KNOWN.map((_, c) => Math.min(1, lift * (.45 + .55 * (.5 + .5 * Math.sin(c * f + ph))) * (.75 + .3 * hash(k, c, 8))));
      const r = reader(known, 30 + k, {[Math.floor(hash(k, 3, 5) * C)]: {h: [null, .12], s: [0, .9]}});
      slabs.setMatrixAt(k, M.makeTranslation(s.x, TOP / 2, s.z));
      for (let c = 0, i = 0; c < C; c++) for (let d = 0; d < DEPTH; d++, i++) {
        const j = c * 6 + (d >> 1), h = r.H[j] * (d & 1 ? .95 : 1);
        pins.setMatrixAt(k * N + i, M.makeTranslation(s.x + colX(c), TOP - LEN / 2 - RAD + .08 + h * RISE, s.z + rowZ(d)));
        pins.setColorAt(k * N + i, (dark ? nightColor : pinColor)(col, h, r.S[j]));
      }
      // this map is at work: a light rising from one of its columns (asking, answering), a ring where it just changed
      if (hash(k, 7, 7) < .78) {
        const c = Math.floor(hash(k, 8, 7) * C), d = Math.floor(hash(k, 9, 7) * DEPTH), up = 1.2 + hash(k, 10, 7) * 2.8;
        const base = new THREE.Vector3(s.x + colX(c), 1.35, s.z + rowZ(d)), color = hash(k, 11, 7) < .42 ? BLUE : hash(k, 11, 7) < .9 ? AMBER : PINK;
        scene.add(line(base, base.clone().add(new THREE.Vector3(0, up, 0)), .018, color, dark ? .75 : .6), orb(base.clone().add(new THREE.Vector3(0, up, 0)), color, .1, .95));
      }
      if (hash(k, 12, 7) < .3) {
        const ring = new THREE.Mesh(new THREE.TorusGeometry(.5 + hash(k, 13, 7) * .4, .016, 8, 64), basic(AMBER, dark ? .9 : .7));
        ring.rotation.x = Math.PI / 2; ring.position.set(s.x + colX(Math.floor(hash(k, 14, 7) * C)), 1.42, s.z + (hash(k, 15, 7) - .5) * MD * .6); scene.add(ring);
      }
    });
    scene.add(pins, slabs);
    corners(new THREE.Vector3(0, .5, -.8 * PITCH_Z), [3.2 * PITCH_X, .5, 1.8 * PITCH_Z], pts);
    tag('你的知识地图', 'you', new THREE.Vector3(0, 1.75, 0), .5, 1);
    return {pts};
  }

  // ---------- build, frame, draw ----------
  let built, view;
  if (kind === 'kir') { built = stack(YOU_READ, LIM, {judge: true}); view = [-30, 15]; }
  else if (kind === 'rsi') { const p = clone(YOU_READ); apply(p, UNI, ROUNDS[0].e, 1); apply(p, UNI, ROUNDS[1].e, 1); built = stack(p, UNI, {loop: true}); view = [-36, 13]; }
  else if (kind === 'split') { built = split(); view = [0, 13]; }
  else { built = field(); view = [11, 48]; }
  const pts = built.pts;
  // the room the words (and the cards under them) leave, and the camera fitted to it
  const r = copy.getBoundingClientRect(), m = 28, foot = 96;
  const room = kind === 'field' ? {x0: 0, x1: vw, y0: 0, y1: vh} : kind === 'split' ? {x0: m, x1: vw - m, y0: r.bottom + 18, y1: vh - foot - 46}
    : {x0: r.right + 70, x1: vw - m - 150, y0: 84, y1: vh - foot};      // room on the right for the layer names
  const look = new THREE.Box3().setFromPoints(pts).getCenter(new THREE.Vector3());
  const a = view[0] * Math.PI / 180, e = view[1] * Math.PI / 180, dir = new THREE.Vector3(Math.sin(a) * Math.cos(e), Math.sin(e), Math.cos(a) * Math.cos(e));
  const v = new THREE.Vector3();
  const extent = dist => {
    camera.position.copy(look).addScaledVector(dir, dist); camera.lookAt(look); camera.clearViewOffset(); camera.updateMatrixWorld();
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    for (const p of pts) { v.copy(p).project(camera); const x = (v.x + 1) / 2 * vw, y = (1 - v.y) / 2 * vh; x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
    return [x0, x1, y0, y1];
  };
  let dist = 200;
  for (let i = 0; i < 12; i++) { const [x0, x1, y0, y1] = extent(dist), s = Math.max((x1 - x0) / (room.x1 - room.x0), (y1 - y0) / (room.y1 - room.y0)); if (Math.abs(s - 1) < .003) break; dist *= s; }
  const [x0, x1, y0, y1] = extent(dist);
  camera.setViewOffset(vw, vh, -((room.x0 + room.x1 - x0 - x1) / 2), -((room.y0 + room.y1 - y0 - y1) / 2), vw, vh); camera.updateMatrixWorld();
  if (built.after) built.after();
  for (const b of billboards) b.quaternion.copy(camera.quaternion);
  // the tags, placed where their points fall on the screen
  const layer = document.querySelector('#labels');
  for (const t of tags) {
    const el = document.createElement('div'); el.className = 'tag ' + t.cls; el.innerHTML = t.html; layer.appendChild(el);
    v.copy(t.at).project(camera);
    const x = (v.x + 1) / 2 * vw + t.dx, y = (1 - v.y) / 2 * vh + t.dy;
    el.style.transform = `translate(${x}px,${y}px) translate(${-t.ax * 100}%,${-t.ay * 100}%)`;
  }
  if (dark) {
    const composer = new EffectComposer(renderer);
    composer.addPass(new RenderPass(scene, camera));
    composer.addPass(new UnrealBloomPass(new THREE.Vector2(vw, vh), .85, .55, .82));
    composer.addPass(new OutputPass());
    composer.render();
  } else renderer.render(scene, camera);
}
