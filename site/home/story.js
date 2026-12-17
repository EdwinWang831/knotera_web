// What the home page tells, as data: the concepts of a course, a reader's knowledge map and how it changes, two
// students, the days, the explanations tried, and the faces of the cards. Shared by the page (home.js) and the stills
// (sketch.js).
import * as THREE from 'three';

export const PAPER = 0xefebe4, PIN = new THREE.Color(0xf8f5ef), AMBER = new THREE.Color(0xe2a73a), PINK = new THREE.Color(0xd7646b);
export const BLUE = new THREE.Color(0x3b5bd6), GREEN = new THREE.Color(0x4f9d69);
export const CONCEPTS = ['上极限', '下极限', '子列', '部分和', '级数收敛', '柯西准则', '比较判别法', '比值判别法', '根值判别法', '绝对收敛',
  '条件收敛', '一致收敛', '逐项求导', '逐项积分', '幂级数', '收敛半径', '泰勒展开', '傅里叶级数', '一致连续', '含参积分'];
// a column's pins, front to back, two per dimension
export const DIMS = ['掌握', '卡点', '时间', '讲法', '自评', '联系'];
export const LIM = 0, UNI = 11, TERM = 13, NAMED = [LIM, 3, 7, UNI, 14, 17];
export const C = CONCEPTS.length, DEPTH = 12, SP = .24, RISE = .6, LEN = .5, RAD = .058, TOP = .62, MW = C * SP, MD = DEPTH * SP;
export const KNOWN = [.55, .72, .5, .86, .8, .6, .74, .55, .42, .7, .5, .58, .62, .5, .82, .66, .9, .4, .56, .3];
export const PITCH_X = MW + 1.7, PITCH_Z = MD + 1.6;      // between the maps of the field
// the layers under the map, when it is lifted: KIR on a glass plate, the raw interactions on the paper
export const Y_MAP = 3.1, Y_KIR = 1.7;
export const nodeZ = c => .9 * Math.sin(c * 1.9 + .4);
// concepts that belong together, drawn as lines on the KIR plate
export const RELATED = [[0, 1], [0, 2], [1, 2], [3, 4], [4, 5], [4, 6], [6, 7], [7, 8], [6, 9], [9, 10], [11, 12], [11, 13], [12, 13],
  [14, 15], [15, 16], [14, 11], [16, 17], [17, 18], [18, 19], [11, 18]];
// what a reader does, by colour: 划线, 疑问, 问 AI, 自测
export const KIND = {mark: AMBER, doubt: PINK, ask: BLUE, test: GREEN};

export const clamp01 = x => Math.min(1, Math.max(0, x));
export const smooth = (a, b, x) => { const t = clamp01((x - a) / (b - a)); return t * t * (3 - 2 * t); };
export const lerp = (a, b, t) => a + (b - a) * t;
export const gauss = (d, s) => Math.exp(-(d * d) / (2 * s * s));
export const hash = (a, b, s) => { const x = Math.sin(a * 127.1 + b * 311.7 + s * 74.7) * 43758.5453; return x - Math.floor(x); };

// ---------- maps ----------
// a reader's map: for each concept and each of its six dimensions, a height H (0…1) and how stuck S (0…1, pink)
export function reader(known, seed, edits = {}) {
  const m = {H: new Float32Array(C * 6), S: new Float32Array(C * 6)};
  for (let c = 0; c < C; c++) {
    const k = .7 * known[c] + .15 * (known[Math.max(0, c - 1)] + known[Math.min(C - 1, c + 1)]);
    for (let j = 0; j < 6; j++) m.H[c * 6 + j] = Math.min(1, k * (.8 + .28 * hash(c, j, seed)));
  }
  for (const c in edits) apply(m, +c, edits[c], 1);
  return m;
}
// move concept c of map m towards e = {h: [heights], s: [stuck]} (null leaves a dimension alone) by t
export function apply(m, c, e, t) {
  e.h && e.h.forEach((v, j) => { if (v != null) m.H[c * 6 + j] = lerp(m.H[c * 6 + j], v, t); });
  e.s && e.s.forEach((v, j) => { if (v != null) m.S[c * 6 + j] = lerp(m.S[c * 6 + j], v, t); });
  return m;
}
export const clone = m => ({H: m.H.slice(), S: m.S.slice()});
export const assign = (out, m) => { out.H.set(m.H); out.S.set(m.S); return out; };
export function mix(a, b, t, out) { for (let i = 0; i < C * 6; i++) { out.H[i] = lerp(a.H[i], b.H[i], t); out.S[i] = lerp(a.S[i], b.S[i], t); } return out; }

// you, reading p.1: 上极限 half known and stuck on its ε characterisation; 一致收敛 and 逐项积分 stuck too
export const YOU = reader(KNOWN, 1, {
  [LIM]: {h: [.38, .3, .9, .28, .7, .35], s: [0, .55]},
  [UNI]: {h: [null, .14], s: [0, .8]},
  [TERM]: {h: [null, .26], s: [0, .5]},
});
// what each thing done on the page does to 上极限's column; `from` is where on the screen it happens
export const EVENTS = [
  {from: 'k1', dim: 0, color: AMBER, e: {h: [.5]}},
  {from: 'k2', dim: 1, color: PINK, e: {h: [null, .1], s: [null, .95]}},
  {from: 'ai', dim: 3, color: BLUE, e: {h: [null, null, null, .62, null, .5]}},
  {from: 'test', dim: 0, color: AMBER, e: {h: [.74, null, null, null, .84]}},
  {from: 'chip', dim: 1, color: AMBER, e: {h: [null, .82], s: [null, 0]}},
];
export const YOU_READ = EVENTS.reduce((m, ev) => apply(m, LIM, ev.e, 1), clone(YOU));
// two students who ask the same question
export const LIN = reader(KNOWN.map(k => k * .78), 7, {[LIM]: {h: [.3, .1, .8, .3, .75, .22], s: [0, .95]}, 2: {h: [null, .15], s: [0, .7]}});
export const ZHOU = reader(KNOWN.map(k => Math.min(1, k * 1.1 + .06)), 13, {[LIM]: {h: [.92, .9, .85, .8, .9, .7]}});
// 上极限 reviewed on these days; every other concept last touched on day 0, each with a half-life of its own.
// As in the 结 engine: the half-life starts at 3 days and doubles with each day it is touched again, up to 60.
export const REVIEWS = [0, 4, 11, 22], DAYS = 30;
const HALF = Array.from({length: C}, (_, c) => [3, 6, 12, 24, 48][Math.floor(hash(c, 9, 3) * 5)]);
export function hold(c, day) {
  if (c !== LIM) return .5 ** (day / HALF[c]);
  let n = 0; while (n + 1 < REVIEWS.length && REVIEWS[n + 1] <= day) n++;
  return .5 ** ((day - REVIEWS[n]) / Math.min(60, 3 * 2 ** n));
}
// three explanations tried on 一致收敛 (定义, 反例, 图); the third works; the kept rule then used on 逐项积分
export const ROUNDS = [
  {c: UNI, e: {h: [null, .3], s: [null, .62]}},
  {c: UNI, e: {h: [null, .5], s: [null, .34]}},
  {c: UNI, e: {h: [.72, .86, null, .86], s: [null, 0]}},
  {c: TERM, e: {h: [null, .78, null, .84], s: [null, 0]}},
];
export const YOU_LATER = ROUNDS.reduce((m, r) => apply(m, r.c, r.e, 1), clone(YOU_READ));

// ---------- shapes and textures ----------
export function roundedRect(w, h, r) {
  const s = new THREE.Shape(), x = -w / 2, y = -h / 2;
  s.moveTo(x + r, y); s.lineTo(x + w - r, y); s.quadraticCurveTo(x + w, y, x + w, y + r); s.lineTo(x + w, y + h - r);
  s.quadraticCurveTo(x + w, y + h, x + w - r, y + h); s.lineTo(x + r, y + h); s.quadraticCurveTo(x, y + h, x, y + h - r);
  s.lineTo(x, y + r); s.quadraticCurveTo(x, y, x + r, y);
  const g = new THREE.ShapeGeometry(s, 12), uv = g.attributes.uv, p = g.attributes.position;
  for (let i = 0; i < uv.count; i++) uv.setXY(i, p.getX(i) / w + .5, p.getY(i) / h + .5);
  return g;
}
export function haloTexture() {
  const cv = document.createElement('canvas'); cv.width = cv.height = 128; const x = cv.getContext('2d');
  const g = x.createRadialGradient(64, 64, 0, 64, 64, 64);
  g.addColorStop(0, 'rgba(255,255,255,.95)'); g.addColorStop(.22, 'rgba(255,255,255,.4)'); g.addColorStop(1, 'rgba(255,255,255,0)');
  x.fillStyle = g; x.fillRect(0, 0, 128, 128);
  const t = new THREE.CanvasTexture(cv); t.colorSpace = THREE.SRGBColorSpace; return t;
}
export const canvasTexture = (w, h, draw, renderer) => {
  const cv = document.createElement('canvas'); cv.width = w; cv.height = h; draw(cv.getContext('2d'));
  const t = new THREE.CanvasTexture(cv); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = renderer.capabilities.getMaxAnisotropy(); return t;
};

// ---------- faces of the cards: answers (600 × 800), explanations tried (500 × 312) ----------
export const UI = '-apple-system,"PingFang SC","Noto Sans SC","Microsoft YaHei",sans-serif', SERIF = '"Songti SC","Noto Serif SC","Microsoft YaHei",serif';
export function rr(ctx, x, y, w, h, r) {
  ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
}
export function para(ctx, text, x, y, w, {size = 27, lh = 41, color = '#4a423b', weight = 400} = {}) {
  ctx.font = `${weight} ${size}px ${UI}`; ctx.fillStyle = color; ctx.textBaseline = 'alphabetic';
  let line = '', n = 0;
  for (const ch of text) { if (ctx.measureText(line + ch).width > w && line) { ctx.fillText(line, x, y + n++ * lh); line = ch; } else line += ch; }
  if (line) ctx.fillText(line, x, y + n * lh);
}
export function face(ctx, tag, [fg, bg], title) {
  ctx.fillStyle = '#fffdf9'; ctx.fillRect(0, 0, 600, 800);
  ctx.font = `500 24px ${UI}`; ctx.textBaseline = 'middle';
  const w = ctx.measureText(tag).width + 44;
  ctx.fillStyle = bg; rr(ctx, 44, 44, w, 46, 23); ctx.fill(); ctx.fillStyle = fg; ctx.fillText(tag, 66, 67);
  ctx.fillStyle = '#211c18'; ctx.font = `600 52px ${SERIF}`; ctx.textBaseline = 'alphabetic'; ctx.fillText(title, 44, 172);
}
// dots of a sequence over n = 1…14, with dashed levels and, if given, a staircase
export function plot(ctx, a, {lo, hi, levels = [], stairs} = {}) {
  const X0 = 64, X1 = 540, Y0 = 216, Y1 = 470, x = n => X0 + (n - 1) / 13 * (X1 - X0), y = v => Y0 + (hi - v) / (hi - lo) * (Y1 - Y0);
  ctx.strokeStyle = 'rgba(33,28,24,.18)'; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(X0 - 20, y(0)); ctx.lineTo(X1 + 20, y(0)); ctx.stroke();
  for (const [v, label, color] of levels) {
    ctx.setLineDash([10, 8]); ctx.strokeStyle = color; ctx.lineWidth = 3; ctx.beginPath(); ctx.moveTo(X0 - 20, y(v)); ctx.lineTo(X1 + 20, y(v)); ctx.stroke();
    ctx.setLineDash([]); ctx.fillStyle = color; ctx.font = `500 22px ${UI}`; ctx.textBaseline = 'bottom'; ctx.textAlign = 'right'; ctx.fillText(label, X1 + 20, y(v) - 6); ctx.textAlign = 'left';
  }
  if (stairs) {
    ctx.strokeStyle = '#e2a73a'; ctx.lineWidth = 5; ctx.beginPath();
    for (let n = 1; n <= 14; n++) { const s = stairs(n); n === 1 ? ctx.moveTo(x(n) - 14, y(s)) : ctx.lineTo(x(n) - 14, y(s)); ctx.lineTo(x(n) + 14, y(s)); }
    ctx.stroke();
  }
  for (let n = 1; n <= 14; n++) { ctx.fillStyle = '#211c18'; ctx.beginPath(); ctx.arc(x(n), y(a(n)), 7, 0, 7); ctx.fill(); }
}
export function cardCounter(ctx) {
  face(ctx, '给小林 · 先举反例', ['#b8434c', 'rgba(215,100,107,.12)'], 'aₙ = (−1)ⁿ');
  plot(ctx, n => (-1) ** n, {lo: -1.7, hi: 1.7, levels: [[1, '上极限 1', '#d18a14'], [-1, '下极限 −1', '#8a7f72']]});
  para(ctx, '它没有极限，可上极限照样存在，等于 1。上极限不要求收敛，看的是「后面还会反复回到的最高处」。', 44, 560, 512);
}
export function cardPicture(ctx) {
  face(ctx, '给小林 · 画出来', ['#b8434c', 'rgba(215,100,107,.12)'], 'βₖ 只会往下走');
  const a = n => (-1) ** n * (1 + 1 / n), beta = k => { const m = k % 2 ? k + 1 : k; return 1 + 1 / m; };
  plot(ctx, a, {lo: -2.1, hi: 1.75, levels: [[1, '上极限 1', '#d18a14']], stairs: beta});
  para(ctx, '黄线是去掉前 k 项后的上确界 βₖ：一路变小，又不会低于 1，所以它有极限。', 44, 560, 512);
}
export function cardProof(ctx) {
  face(ctx, '给小周 · 直接证明', ['#2a3d82', 'rgba(59,91,214,.1)'], '三步');
  [['①', '记 βₖ = sup{ aₙ : n ≥ k }'], ['②', 'k 变大，集合变小，βₖ 单调减少'], ['③', '单调数列必有极限（允许 ±∞）']].forEach(([n, t], i) => {
    ctx.fillStyle = '#3b5bd6'; ctx.font = `600 30px ${UI}`; ctx.fillText(n, 44, 262 + i * 92);
    para(ctx, t, 92, 262 + i * 92, 470, {size: 28, color: '#211c18'});
  });
  ctx.strokeStyle = 'rgba(33,28,24,.1)'; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(44, 530); ctx.lineTo(556, 530); ctx.stroke();
  para(ctx, '所以 lim βₖ 存在，它就是上极限。', 44, 600, 512, {size: 29, color: '#211c18', weight: 600});
}
export function cardQuiz(ctx) {
  face(ctx, '给小周 · 自测一下', ['#8a5a0c', 'rgba(226,167,58,.18)'], '30 秒');
  para(ctx, 'aₙ = (−1)ⁿ + 1/n 的上极限是？', 44, 262, 512, {size: 30, color: '#211c18'});
  ['A　0', 'B　1', 'C　2', 'D　不存在'].forEach((t, i) => {
    const x = 44 + (i % 2) * 264, y = 330 + Math.floor(i / 2) * 120;
    ctx.fillStyle = '#f4efe6'; rr(ctx, x, y, 248, 96, 18); ctx.fill();
    ctx.fillStyle = '#211c18'; ctx.font = `500 30px ${UI}`; ctx.textBaseline = 'middle'; ctx.fillText(t, x + 30, y + 48);
  });
  para(ctx, '答完，它就知道下次该从哪里讲起。', 44, 640, 512, {size: 26, color: '#8a7f72'});
}
export const METHODS = [['第 1 轮', '先讲定义', '自测 1/3', false], ['第 2 轮', '先举反例', '自测 2/3', false], ['第 3 轮', '先画图', '自测 3/3 ✓', true]];
export function methodFace(ctx, [round, name, result, win], done) {
  ctx.fillStyle = '#fffdf9'; ctx.fillRect(0, 0, 500, 312);
  if (done && win) { ctx.strokeStyle = '#e2a73a'; ctx.lineWidth = 10; rr(ctx, 9, 9, 482, 294, 26); ctx.stroke(); }
  ctx.fillStyle = '#8a7f72'; ctx.font = `500 26px ${UI}`; ctx.textBaseline = 'alphabetic'; ctx.fillText(round + ' · 换一种讲法', 40, 72);
  ctx.fillStyle = '#211c18'; ctx.font = `600 64px ${SERIF}`; ctx.fillText(name, 40, 160);
  const text = done ? result : '讲完，做自测…';
  ctx.font = `500 28px ${UI}`; ctx.textBaseline = 'middle';
  const w = ctx.measureText(text).width + 52;
  ctx.fillStyle = !done ? 'rgba(59,91,214,.1)' : win ? 'rgba(226,167,58,.24)' : 'rgba(33,28,24,.07)'; rr(ctx, 40, 208, w, 58, 29); ctx.fill();
  ctx.fillStyle = !done ? '#2a3d82' : win ? '#8a5a0c' : '#6b6259'; ctx.fillText(text, 66, 237);
}
