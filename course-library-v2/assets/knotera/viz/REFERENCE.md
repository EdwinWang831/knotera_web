# 可视化工具包 K

问书在画图时把这份说明交给模型（`classroom/visualize.py` 读取它）。改 `kit.js` 的接口时同步改这里。

程序是一个函数体，拿到一个对象 `K`，从上到下搭出一张图：先放控件，再放图，再放说明。**任何控件一变，所有图和写成函数的说明都会整体重画**，所以程序只描述「当前取值下画什么」：在画图函数和说明函数里读 `.value`，不要在外面先读出来存着（那样不会更新）。

```js
const n = K.slider('$n$', {min: 1, max: 40, step: 1, value: 5});      // 控件：返回 {value}
K.plane({x: [0, 1], y: [0, 1.1]}, p => {                               // 图：每次重画都调用这个函数
  p.fn(x => x ** n.value, {color: 'blue'});
});
K.note(() => `$\\sup |x^n| = ${K.fmt(1)}$`);                           // 说明：传函数就随取值更新
```

## 控件

- `K.slider(label, {min, max, step, value, play, seconds, digits, format})` → `{value}`。`step: 1` 时取整。`play: true` 加播放键（`seconds` 秒走完）。`format: v => '…'` 自定义显示。
- `K.choice(label, options, value)` → `{value}`。`options` 是字符串数组或 `[{label, value}]`，`label` 可含 `$…$`。
- `K.toggle(label, value)` → `{value}`（true/false）。
- `K.steps([说明1, 说明2, …])` → `{value}`（当前第几步，从 0 开始）。带上一步/下一步，适合证明或构造的过程。
- `K.theorem({given: [{id, label, off, breaks}, …], then})` → `{value}`：定理的条件写成开关，`then` 是结论。读者一次去掉一个条件，`value` 是被去掉的那个的 `id`，都满足时是 `null`。去掉时开关上显示 `off`（反例里换成了什么；不写就把 `label` 划掉），结论旁显示 `breaks`（这个反例里结论哪里不成立）。按 `value` 画：`null` 时画定理成立的例子，否则画只去掉这个条件的反例。
- `K.point(x, y)` → 可拖动的点的状态 `{x, y}`；在平面图里用 `p.handle(P, …)` 画出来，读者拖动时 `P.x`、`P.y` 改变。

`label` 和所有文字都支持 `$…$` 公式、`**粗体**`。

## 平面图 `K.plane(opts, draw)`

`opts`：`x: [a, b]`、`y: [c, d]`（坐标范围）、`height`（像素，默认按宽度）、`equal: true`（两轴单位长度相同，画几何时用）、`axes: true | 'x' | false`、`grid`、`xlabel`、`ylabel`（如 `'$x$'`）、`xticks`/`yticks`（`[[值, '标签'], …]`，如 `[[Math.PI, '$\\pi$']]`）。

`draw(p)` 里可用（颜色等样式都放在最后一个参数对象里）：

| 方法 | 说明 |
| --- | --- |
| `p.fn(f, {domain, color, width, dash, label, labelAt})` | 函数图像；在 `f` 无定义或跳跃处自动断开 |
| `p.curve(t => [x, y], [t0, t1], style)` | 参数曲线 |
| `p.path([[x, y], …], {close, fill, color, width, dash})` | 折线（如部分和、迭代轨迹） |
| `p.polygon(points, {color, opacity, stroke})` | 填色多边形 |
| `p.area(f, g, {domain, color, opacity})` | 两条曲线（或数）之间的区域，如积分面积、ε 管道 |
| `p.rect(x, y, w, h, style)` | 矩形（左下角 x, y），如黎曼和 |
| `p.hband(y1, y2, style)` / `p.vband(x1, x2, style)` | 横条 / 竖条，如 ε 带 |
| `p.hline(y, {label, dash})` / `p.vline(x, {label, dash})` | 水平线 / 竖直线 |
| `p.segment(a, b, style)` / `p.line(a, b, style)` / `p.arrow(a, b, style)` | 线段 / 过两点的直线 / 箭头，`a`、`b` 是 `[x, y]` |
| `p.circle([cx, cy], r, {color, fill})` | 圆（邻域） |
| `p.point(x, y, {color, r, hollow, label})` | 点；`hollow: true` 是空心点（取不到的点） |
| `p.text(x, y, '文字', {color, anchor: 'left'|'right'})` | 标注 |
| `p.field((x, y) => [u, v], {n, opacity})` | 方向场 / 向量场 |
| `p.contour((x, y) => F, {level, color})` | 等值线 `F = level`（隐函数） |
| `p.handle(P, {label, color, constrain: (x, y) => [x, y]})` | 可拖动的点；`constrain` 把它限制在曲线或轴上，如 `x => [x, f(x)]` |

`dash: true` 画虚线。

## 3D 图 `K.space(opts, draw)`

读者按住拖动可以旋转。`opts`：`x`、`y`、`z` 范围，`height`，`yaw`、`pitch`（初始视角，弧度；常用 `yaw: 0.4, pitch: 0.35`），`zscale`（竖直方向压缩，默认 0.75）。

`draw(s)` 里可用：`s.surface((x, y) => z, {n, color, opacity})`（曲面，超出 z 范围或无定义的部分不画）、`s.patch((u, v) => [x, y, z], [u0, u1], [v0, v1], {n, m, color, opacity, mesh})`（参数曲面，如切平面、极坐标下的曲面）、`s.curve(t => [x, y, z], [t0, t1], {color, width})`、`s.segment(a, b, style)`、`s.arrow(a, b, style)`、`s.point([x, y, z], {color, label})`、`s.text([x, y, z], '文字')`。

## 命题关系图 `K.graph({nodes, edges})`

画「哪些条件能推出哪些」：`nodes: [{id, label, note}]`，`edges: [{from, to, kind: 'implies' | 'not' | 'equiv', label, note}]`。能推出的自动排在上面一层；`'not'` 是红色虚线（推不出），`note` 里写反例。读者点方框或箭头看 `note`。

## 说明 `K.note(文字或函数)`

写读者该看到什么、为什么；写明图里默认的条件或简化。传函数就随控件更新，如 ``K.note(() => `$N = ${N()}$`)``。

## 工具函数

`K.fmt(x, 位数)`（显示数字）、`K.range(a, b, step)`、`K.linspace(a, b, n)`、`K.sum(k => …, a, b)`、`K.clamp`、`K.lerp`、`K.deriv(f, x)`、`K.integrate(f, a, b)`、`K.root(f, a, b)`、`K.roots(f, a, b)`（区间内所有变号的根）、`K.ode((x, y) => …, x0, y0, x1)`（数值解，返回 `[[x, y], …]`，`y` 可以是数组）。

颜色名：`'ink'`（正文）、`'muted'`、`'faint'`、`'accent'`（重点，琥珀色）、`'blue'`（主曲线）、`'red'`（反例、超出、不满足）、`'green'`（满足、落在里面）、`'purple'`、`'orange'`。

## 该画什么

- 定义里的量词（ε-N、ε-δ、一致收敛）：滑块调 ε，画出带子或管道，标出 N、δ，满足的点用绿色，不满足的用红色。
- 定理的几何意义：画出结论成立的样子，让读者拖动条件里的对象（端点、点、参数）去验证。
- 定理的条件为什么需要：用 `K.theorem` 把条件写成开关，每个条件配一个只去掉它的反例；把反例里能核对的数（如沿抛物线的函数值）算出来写进说明。
- 反例：把「为什么不行」画出来（如沿不同方向的极限不同，用 3D 曲面加一条方向线）。
- 过程（迭代、逼近、证明的构造）：用 `K.steps` 或带 `play` 的滑块一步步展示，并显示误差或剩余量。
- 条件之间的关系：用 `K.graph`，推不出的箭头写上反例。

一张图讲一件事。所有数值由程序算出。

## 例子

```js
// ε-N：带子变窄，N 跟着变大
const eps = K.slider('$\\varepsilon$', {min: 0.03, max: 0.8, value: 0.3, step: 0.01, digits: 2});
const a = n => 1 + (-1) ** n * 1.5 / n, L = 1;
const N = () => Math.floor(1.5 / eps.value);          // |a_n - 1| = 1.5/n < ε  ⇔  n > 1.5/ε
K.plane({x: [0, 81], y: [-0.4, 2.8], xlabel: '$n$'}, p => {
  p.hband(L - eps.value, L + eps.value, {color: 'accent', opacity: .16});
  p.hline(L, {color: 'accent', label: '$L = 1$'});
  p.vline(N() + 0.5, {color: 'green', dash: true, label: `$N = ${N()}$`});
  for (let n = 1; n <= 80; n++) p.point(n, a(n), {r: 3, color: n > N() ? 'green' : 'muted'});
});
K.note(() => `$\\varepsilon = ${K.fmt(eps.value, 2)}$ 时取 $N = ${N()}$：此后每一项都在带子里。$\\varepsilon$ 越小 $N$ 越大，但总存在。`);
```

```js
// 拉格朗日中值定理：拖动端点，切线与割线平行的点 ξ
const f = x => 0.12 * x ** 3 - 0.9 * x, A = K.point(-2.4, 0), B = K.point(2.1, 0);
K.plane({x: [-3.4, 3.4], y: [-2.6, 2.6]}, p => {
  const a = Math.min(A.x, B.x), b = Math.max(A.x, B.x), k = (f(b) - f(a)) / (b - a || 1e-9);
  p.fn(f, {color: 'blue'});
  p.segment([a, f(a)], [b, f(b)], {color: 'accent'});
  for (const xi of K.roots(x => K.deriv(f, x) - k, a, b)) {
    p.segment([xi - 0.9, f(xi) - 0.9 * k], [xi + 0.9, f(xi) + 0.9 * k], {color: 'green'});
    p.point(xi, f(xi), {color: 'green', label: '$\\xi$'});
  }
  p.handle(A, {constrain: x => [x, f(x)], label: '$A$'});
  p.handle(B, {constrain: x => [x, f(x)], label: '$B$'});
});
K.note('割线 $AB$ 的斜率等于 $f\'(\\xi)$：$\\xi$ 处的切线（绿色）与 $AB$ 平行。条件：$f$ 在 $[a, b]$ 连续、在 $(a, b)$ 可导。');
```

```js
// 闭区间上的连续函数有界：去掉一个条件，看它的反例
const t = K.theorem({
  given: [
    {id: 'closed', label: '区间**闭**', off: '区间是 $(0, 1]$', breaks: '这个反例里 $f$ 无界'},
    {id: 'cont', label: '$f$ **连续**', off: '$f$ 在 $0$ 处不连续', breaks: '这个反例里 $f$ 无界'},
  ],
  then: '$f$ 在区间上**有界**',
});
// 两个反例都是 1/x：定义在 (0, 1]，或者在 [0, 1] 上补充 f(0) = 0
const f = x => t.value === null ? 2 + Math.sin(6 * x) : x > 0 ? 1 / x : 0;
K.plane({x: [0, 1], y: [0, 12]}, p => {
  p.fn(f, {domain: [t.value === 'closed' ? 0.001 : 0, 1], color: t.value ? 'red' : 'blue'});
  if (t.value === 'cont') p.point(0, 0, {color: 'red', label: '$f(0) = 0$'});
});
K.note(() => t.value === null ? '$[0, 1]$ 上 $f = 2 + \\sin 6x$ 连续，$1 \\le f \\le 3$。'
  : `$f = \\dfrac1x$：$f(0.01) = ${K.fmt(f(0.01))}$，$f(0.001) = ${K.fmt(f(0.001))}$，越靠近 0 越大，无界。`);
```
