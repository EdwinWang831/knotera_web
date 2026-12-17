// The iPad's screen: knotera's two-page reader drawn onto a canvas. Left, the original page with the reader's marks
// where they really are on the sample (数学分析下册, p.1); right, 「你的第 1 页」 with a card for each mark, at the height of
// its line and joined to it by a pen line, as the app shows them.
//
// Options let the home page step through a reading: `marks` (the two marks and their cards), `ai` (what the AI said
// about the question: true for the usual answer, or the words of another), `test` (a self-test answered), `solved`
// (the question marked 弄懂了), `ask` (a question typed into the ask box). With none given it draws the page as the stage shows it. Returns where things are on the canvas,
// in canvas pixels, so lights and cards can leave from them.
export const SCREEN = {w: 2048, h: 1436};

const UI = '-apple-system,"PingFang SC","Noto Sans SC","Microsoft YaHei",sans-serif';
const SERIF = '"Songti SC","Noto Serif SC","Source Han Serif SC","Microsoft YaHei",serif';
const PEN = '"Kaiti SC","STKaiti","KaiTi","Noto Serif SC",serif';
const INK = '#211c18', MUTE = '#8a7f72', PEN_INK = '#2a3d82', AI_INK = '#3b5bd6';
const MARK = {yellow: 'rgba(226,176,67,.42)', pink: 'rgba(215,100,107,.38)'};
const BAR = {yellow: '#e2b043', pink: '#d7646b', ai: AI_INK, test: '#e2a73a'};

// the marks on p.1 of the sample (assets/knotera/book.js): rectangles as fractions of the cropped page
export const MARKS = [
  {id: 'k1', color: 'yellow', rects: [[.112, .525, .788, .021], [.31, .577, .39, .072]],
   note: '上极限 = 去掉前 k 项后上确界 βₖ 的极限。βₖ 单调减少，所以这个极限一定存在。'},
  {id: 'k2', color: 'pink', rects: [[.14, .804, .732, .021]],
   note: '为什么邻域里要有「无穷多项」，而右边只能有「有限多项」？少一个条件会怎样？', question: true},
];
const AI_SAID = '拿 aₙ = (−1)ⁿ 试试：−1 附近也有无穷多项，可它右边还有无穷多个 1，所以 −1 不是上极限。「右边只有有限多项」保证 A 是最大的那个。';

function wrap(ctx, text, width) {
  const lines = []; let line = '';
  for (const ch of text) { if (ctx.measureText(line + ch).width > width && line) { lines.push(line); line = ch; } else line += ch; }
  if (line) lines.push(line);
  return lines;
}
function round(ctx, x, y, w, h, r) {
  ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
}
function paperCard(ctx, x, y, w, h, bar) {
  ctx.save(); ctx.shadowColor = 'rgba(40,30,20,.12)'; ctx.shadowBlur = 22; ctx.shadowOffsetY = 6;
  ctx.fillStyle = '#fffdf9'; round(ctx, x, y, w, h, 18); ctx.fill(); ctx.restore();
  ctx.fillStyle = bar; round(ctx, x, y + 16, 7, h - 32, 3.5); ctx.fill();
}
function chip(ctx, x, y, text, fg, bg) {
  ctx.font = `500 22px ${UI}`; ctx.textBaseline = 'middle';
  const w = ctx.measureText(text).width + 52;
  ctx.fillStyle = bg; round(ctx, x, y, w, 40, 20); ctx.fill();
  ctx.fillStyle = fg; ctx.fillText(text, x + 26, y + 20);
  return w;
}

export function drawReader(ctx, page, {marks = true, ai = false, test = false, solved = false, ask = ''} = {}) {
  const {w: W, h: H} = SCREEN, spots = {};
  ctx.fillStyle = '#efebe4'; ctx.fillRect(0, 0, W, H);
  // top bar
  ctx.fillStyle = MUTE; ctx.font = `500 26px ${UI}`; ctx.textBaseline = 'middle';
  ctx.fillText('数学分析下册 · 第一章 数项级数', 76, 46);
  ctx.textAlign = 'right'; ctx.fillText('1 / 5', W - 76, 46); ctx.textAlign = 'left';
  // left: the original page
  const PX = 70, PY = 92, PW = 900, PH = 1300;
  ctx.save(); ctx.shadowColor = 'rgba(40,30,20,.16)'; ctx.shadowBlur = 30; ctx.shadowOffsetY = 8;
  ctx.fillStyle = '#fff'; ctx.fillRect(PX, PY, PW, PH); ctx.restore();
  if (page) ctx.drawImage(page, PX, PY, PW, PH);
  for (const m of MARKS) {
    const [x, y, w, h] = m.rects[0]; spots[m.id] = [PX + (x + w / 2) * PW, PY + (y + h / 2) * PH];
    if (marks) for (const [x, y, w, h] of m.rects) {
      ctx.save(); ctx.globalCompositeOperation = 'multiply'; ctx.fillStyle = MARK[m.color];
      round(ctx, PX + x * PW - 4, PY + y * PH - 3, w * PW + 8, h * PH + 6, 5); ctx.fill(); ctx.restore();
    }
  }
  // the fold
  const g = ctx.createLinearGradient(PX + PW, 0, PX + PW + 60, 0);
  g.addColorStop(0, 'rgba(60,45,30,.14)'); g.addColorStop(1, 'rgba(60,45,30,0)');
  ctx.fillStyle = g; ctx.fillRect(PX + PW, PY, 60, PH);
  // right: 你的第 1 页, dotted paper
  const RX = PX + PW + 40, RW = W - RX - 70;
  ctx.fillStyle = '#f7f3ec'; ctx.fillRect(RX, PY, RW, PH);
  ctx.fillStyle = 'rgba(120,100,80,.16)';
  for (let y = PY + 30; y < PY + PH; y += 30) for (let x = RX + 24; x < RX + RW; x += 30) { ctx.beginPath(); ctx.arc(x, y, 1.6, 0, 7); ctx.fill(); }
  ctx.fillStyle = INK; ctx.font = `600 44px ${SERIF}`; ctx.fillText('你的第 1 页', RX + 56, PY + 70);
  ctx.fillStyle = MUTE; ctx.font = `400 24px ${UI}`;
  ctx.fillText(!marks ? '这一页还没有标记' : solved ? '2 处标记 · 疑问已经弄懂' : '2 处标记 · 1 个疑问还没弄懂', RX + 56, PY + 118);
  // above the marks' cards: what the AI said about the question, and a self-test
  let top = PY + 160;
  spots.top = [RX + RW / 2, top + 90];
  if (ai) {
    ctx.font = `400 28px ${UI}`;
    const lines = wrap(ctx, typeof ai === 'string' ? ai : AI_SAID, RW - 150), ch = 92 + lines.length * 42;
    paperCard(ctx, RX + 52, top, RW - 104, ch, BAR.ai);
    chip(ctx, RX + 86, top + 22, 'AI', '#fff', AI_INK);
    ctx.fillStyle = INK; ctx.font = `400 28px ${UI}`; ctx.textBaseline = 'alphabetic';
    lines.forEach((l, i) => ctx.fillText(l, RX + 86, top + 104 + i * 42));
    spots.ai = [RX + RW / 2, top + ch / 2]; top += ch + 24;
  }
  if (test) {
    const ch = 132;
    paperCard(ctx, RX + 52, top, RW - 104, ch, BAR.test);
    const w = chip(ctx, RX + 86, top + 22, '自测', '#8a5a0c', 'rgba(226,167,58,.18)');
    ctx.fillStyle = INK; ctx.font = `400 28px ${UI}`; ctx.fillText('aₙ = (−1)ⁿ + 1/n 的上极限是？', RX + 86 + w + 18, top + 42);
    chip(ctx, RX + 86, top + 74, '1　✓ 答对了', '#2f7a4a', 'rgba(47,122,74,.12)');
    spots.test = [RX + RW / 2, top + ch / 2]; top += ch + 24;
  }
  // a card for each mark, level with its line, joined to it by a pen line
  let below = top - 28;
  if (marks) for (const m of MARKS) {
    const [x, y, w, h] = m.rects[0], lineY = PY + (y + h / 2) * PH;
    ctx.font = `400 32px ${PEN}`;
    const lines = wrap(ctx, m.note, RW - 150), ch = 46 + lines.length * 48 + (m.question ? 58 : 0);
    const cy = Math.max(lineY - 60, below + 28);
    ctx.strokeStyle = 'rgba(42,61,130,.55)'; ctx.lineWidth = 2.2; ctx.beginPath();
    ctx.moveTo(PX + (x + w) * PW + 6, lineY); ctx.bezierCurveTo(RX - 10, lineY, RX + 10, cy + 40, RX + 52, cy + 40); ctx.stroke();
    paperCard(ctx, RX + 52, cy, RW - 104, ch, BAR[m.color]);
    ctx.fillStyle = PEN_INK; ctx.font = `400 32px ${PEN}`; ctx.textBaseline = 'alphabetic';
    lines.forEach((l, i) => ctx.fillText(l, RX + 86, cy + 60 + i * 48));
    if (m.question) {
      const by = cy + ch - 56;
      if (solved) chip(ctx, RX + 86, by, '弄懂了 ✓', '#8a5a0c', 'rgba(226,167,58,.2)');
      else chip(ctx, RX + 86, by, '还没弄懂', '#b8434c', 'rgba(215,100,107,.12)');
      spots.chip = [RX + 160, by + 20];
    }
    ctx.textBaseline = 'middle';
    below = cy + ch;
  }
  // ask this page
  const ay = PY + PH - 110; ctx.save(); ctx.shadowColor = 'rgba(40,30,20,.14)'; ctx.shadowBlur = 20; ctx.shadowOffsetY = 5;
  ctx.fillStyle = '#fffdf9'; round(ctx, RX + 52, ay, RW - 104, 72, 36); ctx.fill(); ctx.restore();
  ctx.textBaseline = 'middle';
  if (ask) { ctx.fillStyle = INK; ctx.font = `500 28px ${UI}`; ctx.fillText(ask, RX + 96, ay + 36); }
  else { ctx.fillStyle = MUTE; ctx.font = `400 26px ${UI}`; ctx.fillText('问这一页…', RX + 96, ay + 36); }
  spots.ask = [RX + RW / 2, ay + 36];
  return spots;
}
