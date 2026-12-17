/* 拆定理: five theorems of 多元函数的极限与连续 (the course's chapter 13) written by hand against the kit, each with its
   conditions as switches (K.theorem). Switching a condition off shows a counterexample for that condition alone; every
   number the notes quote is computed by the program. Each `run` is an ordinary function of K and runs in the sandbox
   on its own, so it uses nothing from outside itself. theorems.html shows them. */
window.KnoteraTheorems = {
  chapter: '多元函数的极限与连续',
  items: [
    {
      id: 'polar-bound',
      title: '用极坐标判断二元函数的极限',
      caption: '代入 x = r cos θ、y = r sin θ 之后，只看每条射线够不够？把「对所有 θ 成立」去掉，看看哪里出了问题。',
      run: function (K) {
        const t = K.theorem({
          given: [
            {id: 'uniform', label: '有只与 $r$ 有关的 $g(r)$，使 $|f - A| \\le g(r)$ 对**所有** $\\theta$ 成立',
             off: '只知道沿每条射线 $f \\to A$', breaks: '这个反例里极限不存在'},
            {id: 'small', label: '$g(r) \\to 0\\ (r \\to 0^+)$', off: '$g(r)$ 不趋于 $0$', breaks: '这个反例里极限不存在'},
          ],
          then: '$\\lim\\limits_{(x, y) \\to (0, 0)} f(x, y) = A$',
        });
        const deg = K.slider('射线方向 $\\theta$', {min: 0.5, max: 90, step: 0.5, value: 8, format: v => v + '°', play: true, seconds: 8});
        // A = 0 in all three; f is left undefined at the origin, which a limit does not look at
        const CASES = {
          none: {f: (x, y) => x * x * y / (x * x + y * y), tex: '\\dfrac{x^2 y}{x^2 + y^2}'},
          uniform: {f: (x, y) => x * x * y / (x ** 4 + y * y), tex: '\\dfrac{x^2 y}{x^4 + y^2}'},
          small: {f: (x, y) => x * y / (x * x + y * y), tex: '\\dfrac{xy}{x^2 + y^2}'},
        };
        const along = (f, th) => r => Math.abs(f(r * Math.cos(th), r * Math.sin(th)));
        // the best bound there can be: the largest |f − A| over all rays at each r. The rays are packed towards θ = 0,
        // where the humps of x²y/(x⁴ + y²) crowd into the origin.
        const best = new Map(), bound = key => {
          if (!best.has(key)) best.set(key, Array.from({length: 120}, (_, i) => {
            const r = (i + 1) / 120;
            let m = 0;
            for (let j = 1; j <= 400; j++) m = Math.max(m, along(CASES[key].f, Math.PI / 2 * (j / 400) ** 2)(r));
            return [r, m];
          }));
          return best.get(key);
        };
        const tex = v => {   // a number for TeX, small ones as m × 10ᵉ
          const a = Math.abs(v);
          if (a === 0 || (a >= 1e-3 && a < 1e6)) return K.fmt(v, 4);
          let e = Math.floor(Math.log10(a)), m = v / 10 ** e;
          if (Math.abs(+m.toFixed(2)) >= 10) { m /= 10; e += 1; }
          return `${K.fmt(m, 2)} \\times 10^{${e}}`;
        };
        K.plane({x: [0, 1], y: [0, 0.62], height: 300, xlabel: '$r$', ylabel: '$|f - A|$'}, p => {
          const key = t.value || 'none', f = CASES[key].f, env = bound(key), end = env[env.length - 1], col = key === 'none' ? 'green' : 'red';
          for (const d of [1, 2, 4, 8, 15, 25, 40, 60, 90]) p.fn(along(f, d * Math.PI / 180), {color: 'faint', width: 1.1});
          if (key === 'none') p.fn(r => r, {color: 'accent', dash: true, width: 1.4, label: '$g(r) = r$', labelAt: 0.5});
          p.path(env, {color: col, width: 2.8});
          p.text(0.98, end[1] + 0.035, '所有射线里最大的 $|f - A|$', {anchor: 'right', color: col});
          p.fn(along(f, deg.value * Math.PI / 180), {color: 'blue', width: 2.4});
        });
        K.note(() => {
          const key = t.value || 'none', f = CASES[key].f, on = along(f, deg.value * Math.PI / 180), env = bound(key);
          const sup = r => env[Math.round(r * 120) - 1][1];
          const ray = `蓝线是 $\\theta = ${deg.value}°$ 这条射线：$r = 0.01$ 时 $|f| = ${tex(on(0.01))}$，$r = 10^{-6}$ 时 $|f| = ${tex(on(1e-6))}$。`;
          if (key === 'none') return `$f = ${CASES.none.tex}$，$A = 0$。$|f| = r\\cos^2\\theta\\,|\\sin\\theta| \\le r$：$g(r) = r$ 对所有 $\\theta$ 都管用，并且趋于 0。` + ray +
            `绿线是每个 $r$ 上所有射线里最大的 $|f|$，$r = 0.1$ 时约 ${K.fmt(sup(0.1), 3)}，它也趋于 0。所以 $\\lim f = 0$。`;
          if (key === 'uniform') return `$f = ${CASES.uniform.tex}$，$A = 0$。沿每条射线 $f$ 都趋于 0。` + ray +
            `可射线越贴近 $x$ 轴，峰就越靠近原点，峰高却总是 $\\tfrac12$：红线在每个 $r$ 上都约等于 ${K.fmt(sup(0.1), 3)}，找不到只与 $r$ 有关、又趋于 0 的界。` +
            `沿抛物线 $y = x^2$：$f(0.1, 0.01) = ${tex(f(0.1, 0.01))}$，$f(0.001, 10^{-6}) = ${tex(f(0.001, 1e-6))}$。所以极限不存在。`;
          return `$f = ${CASES.small.tex}$。$|f| = |\\sin\\theta\\cos\\theta| \\le \\tfrac12$：这个界与 $\\theta$ 无关，可它不趋于 0。` +
            `沿 $y = kx$，$f$ 恒等于 $\\dfrac{k}{1 + k^2}$：$k = 1$ 时是 ${K.fmt(f(0.001, 0.001), 3)}，$k = 0$ 时是 ${K.fmt(f(0.001, 0), 3)}。不同方向不同值，极限不存在。`;
        });
      },
    },
    {
      id: 'extreme-value',
      title: '有界闭域上连续函数的最值定理',
      caption: '三个条件各防住一种失败。拖动 P，看 f(P) 能不能越过最大值。',
      run: function (K) {
        const t = K.theorem({
          given: [
            {id: 'bounded', label: '$D$ **有界**', off: '$D$ 是无限长的带子', breaks: '这个反例里 $f$ 无界，没有最大值和最小值'},
            {id: 'closed', label: '$D$ **闭**（含边界）', off: '$D$ 不含边界', breaks: '这个反例里取不到最大值和最小值'},
            {id: 'cont', label: '$f$ 在 $D$ 上**连续**', off: '$f$ 在原点不连续', breaks: '这个反例里 $f$ 无界，没有最大值'},
          ],
          then: '$f$ 在 $D$ 上有界，并且**取到**最大值和最小值',
        });
        const P = K.point(0.35, -0.25);
        const toDisk = r => (x, y) => { const d = Math.hypot(x, y); return d > r ? [x * r / d, y * r / d] : [x, y]; };
        const sum = (x, y) => x + y;
        const CASES = {
          none: {f: sum, inside: (x, y) => x * x + y * y <= 1, keep: toDisk(1)},
          bounded: {f: sum, inside: (x, y) => Math.abs(y) <= 0.6, keep: (x, y) => [x, Math.max(-0.6, Math.min(0.6, y))], strip: true},
          closed: {f: sum, inside: (x, y) => x * x + y * y < 1, keep: toDisk(0.995), open: true},
          // f(0, 0) = 0 by definition; its level curves are drawn from 1/(x² + y²) alone
          cont: {f: (x, y) => x || y ? 1 / (x * x + y * y) : 0, level: (x, y) => 1 / (x * x + y * y), inside: (x, y) => x * x + y * y <= 1, keep: toDisk(1)},
        };
        // x + y on the closed unit disk: its largest and smallest values, looked for on the edge, where a linear function has them
        const edge = K.linspace(0, 2 * Math.PI, 3601).map(a => [Math.cos(a), Math.sin(a)]);
        const hi = edge.reduce((b, q) => q[0] + q[1] > b[0] + b[1] ? q : b), lo = edge.reduce((b, q) => q[0] + q[1] < b[0] + b[1] ? q : b);
        K.plane({x: [-1.6, 1.6], y: [-1.2, 1.2], equal: true}, p => {
          const key = t.value || 'none', c = CASES[key], level = c.level || c.f;
          [P.x, P.y] = c.keep(P.x, P.y);
          if (c.strip) {
            p.polygon([[-3, -0.6], [3, -0.6], [3, 0.6], [-3, 0.6]], {color: 'accent', opacity: .12});
            p.hline(0.6, {color: 'accent', width: 1.8}); p.hline(-0.6, {color: 'accent', width: 1.8});
            p.arrow([1.05, 0.85], [1.5, 0.85], {color: 'accent', width: 1.6}); p.arrow([-1.05, 0.85], [-1.5, 0.85], {color: 'accent', width: 1.6});
            p.text(0, 0.85, '$D$ 向两边无限延伸', {color: 'accent'});
          } else p.path(edge.filter((_, i) => i % 20 === 0), {close: true, fill: 'accent', fillOpacity: .12, color: 'accent', width: 1.8, dash: c.open ? '6 5' : null});
          for (const v of key === 'cont' ? [1.5, 3, 6, 15] : [-1.5, -1, -0.5, 0, 0.5, 1, 1.5])
            p.contour((x, y) => c.inside(x, y) ? level(x, y) : NaN, {level: v, color: 'muted', width: 1, opacity: .5});
          if (key === 'none' || key === 'closed') {
            const col = c.open ? 'red' : 'green';
            p.point(hi[0], hi[1], {color: col, hollow: c.open, label: c.open ? '$\\sqrt2$ 在边界上，不在 $D$ 里' : '最大值 $\\sqrt2$'});
            p.point(lo[0], lo[1], {color: col, hollow: c.open, label: c.open ? '$-\\sqrt2$ 也取不到' : '最小值 $-\\sqrt2$'});
          }
          if (key === 'cont') p.point(0, 0, {color: 'red', label: '$f(0, 0) = 0$，附近 $f \\to +\\infty$'});
          p.handle(P, {label: '$P$', constrain: c.keep});
        });
        K.note(() => {
          const key = t.value || 'none', c = CASES[key], here = `$P = (${K.fmt(P.x, 2)}, ${K.fmt(P.y, 2)})$，$f(P) = ${K.fmt(c.f(P.x, P.y), 3)}$。`;
          if (key === 'none') return here + `$f = x + y$ 在闭圆盘 $D$ 上的最大值 $${K.fmt(hi[0] + hi[1], 4)}$、最小值 $${K.fmt(lo[0] + lo[1], 4)}$ 都在边界上取到，而边界属于 $D$。怎么拖 $P$，$f(P)$ 都越不过它们。`;
          if (key === 'closed') return here + `同样的 $f = x + y$，$D$ 换成不含边界的开圆盘：$f$ 仍然有界，也能任意接近 $\\sqrt2 \\approx ${K.fmt(Math.SQRT2, 4)}$（把 $P$ 拖到右上方试试），可让 $f = \\sqrt2$ 的点在边界上，不属于 $D$，所以**取不到**最大值，最小值也一样。`;
          if (key === 'bounded') return here + `$D$ 是闭的带子 $|y| \\le 0.6$，但沿 $x$ 方向无限长：$f(10, 0) = ${K.fmt(c.f(10, 0))}$，$f(1000, 0) = ${K.fmt(c.f(1000, 0))}$。$f$ 无界，没有最大值，也没有最小值。`;
          return here + `$D$ 还是闭圆盘，可 $f = \\dfrac{1}{x^2 + y^2}$（补充 $f(0, 0) = 0$）在原点不连续：$f(0.1, 0) = ${K.fmt(c.f(0.1, 0))}$，$f(0.01, 0) = ${K.fmt(c.f(0.01, 0))}$，越靠近原点越大，没有最大值。`;
        });
      },
    },
    {
      id: 'uniform-continuity',
      title: '有界闭域上连续函数的一致连续性定理',
      caption: '绿圈是在 P 处管用的 δ。条件都在时，δ 有一个正的下限；去掉一个条件，P 走到某处时 δ 就缩成一个点。',
      run: function (K) {
        const t = K.theorem({
          given: [
            {id: 'bounded', label: '$D$ **有界**', off: '$D$ 是无限长的带子', breaks: '这个反例里不一致连续'},
            {id: 'closed', label: '$D$ **闭**（含边界）', off: '$D$ 不含边界', breaks: '这个反例里不一致连续'},
            {id: 'cont', label: '$f$ 在 $D$ 上**连续**', off: '$f$ 在 $x = 0$ 处跳跃', breaks: '这个反例里不一致连续'},
          ],
          then: '$f$ 在 $D$ 上**一致连续**：对每个 $\\varepsilon > 0$，有一个对 $D$ 中所有点都管用的 $\\delta$',
        });
        const eps = K.slider('$\\varepsilon$', {min: 0.1, max: 0.9, step: 0.01, value: 0.3, digits: 2});
        const P = K.point(0.45, 0.2);
        const toDisk = r => (x, y) => { const d = Math.hypot(x, y); return d > r ? [x * r / d, y * r / d] : [x, y]; };
        const CASES = {
          none: {f: (x, y) => x * x + y * y, inside: (x, y) => x * x + y * y <= 1, keep: toDisk(1), tex: 'x^2 + y^2'},
          bounded: {f: (x, y) => x * x, inside: (x, y) => Math.abs(y) <= 0.6, keep: (x, y) => [x, Math.max(-0.6, Math.min(0.6, y))], strip: true,
                    tex: 'x^2', probes: [[1, 0], [10, 0], [100, 0]], where: '$x = 1$、$10$、$100$'},
          closed: {f: (x, y) => Math.sin(1 / (1 - Math.hypot(x, y))), inside: (x, y) => Math.hypot(x, y) < 1, keep: toDisk(0.995), open: true,
                   tex: '\\sin\\dfrac{1}{1 - \\sqrt{x^2 + y^2}}', probes: [[0.5, 0], [0.9, 0], [0.99, 0]], where: '$r = 0.5$、$0.9$、$0.99$'},
          cont: {f: (x, y) => x >= 0 ? 1 : 0, inside: (x, y) => x * x + y * y <= 1, keep: toDisk(1),
                 tex: '\\begin{cases} 1, & x \\ge 0 \\\\ 0, & x < 0 \\end{cases}', probes: [[-0.5, 0], [-0.1, 0], [-0.01, 0]], where: '$x = -0.5$、$-0.1$、$-0.01$'},
        };
        const RADII = Array.from({length: 70}, (_, i) => 1e-7 * Math.pow(3e7, i / 69));   // 10⁻⁷ … 3, each about 28% past the last
        // the δ at (x, y): the largest radius within which every point Q of D has |f(Q) − f(P)| < ε, looked for on circles
        // around P — up the ladder of radii to the first circle that has a bad Q, then halving between the last two
        const delta = (c, x, y, e) => {
          const fp = c.f(x, y);
          const bad = r => {
            for (let k = 0; k < 48; k++) {
              const a = 2 * Math.PI * (k + 0.5) / 48, qx = x + r * Math.cos(a), qy = y + r * Math.sin(a);
              if (c.inside(qx, qy) && !(Math.abs(c.f(qx, qy) - fp) < e)) return true;
            }
            return false;
          };
          let good = 0;
          for (const r of RADII) {
            if (bad(r)) {
              let lo = good, hi = r;
              for (let i = 0; i < 12; i++) { const m = (lo + hi) / 2; if (bad(m)) hi = m; else lo = m; }
              return lo;
            }
            good = r;
          }
          return good;
        };
        const lows = new Map(), lowest = (key, e) => {   // the smallest δ over a grid of D and its edge; it changes only with ε
          if (!lows.has(key + e)) {
            const c = CASES[key];
            let m = Infinity;
            for (let i = -8; i <= 8; i++) for (let j = -8; j <= 8; j++) if (c.inside(i / 8, j / 8)) m = Math.min(m, delta(c, i / 8, j / 8, e));
            for (let k = 0; k < 32; k++) m = Math.min(m, delta(c, Math.cos(k * Math.PI / 16), Math.sin(k * Math.PI / 16), e));
            lows.set(key + e, m);
          }
          return lows.get(key + e);
        };
        const dec = v => String(+v.toPrecision(2));
        const ring = K.linspace(0, 2 * Math.PI, 181).map(a => [Math.cos(a), Math.sin(a)]);
        K.plane({x: [-1.6, 1.6], y: [-1.2, 1.2], equal: true}, p => {
          const key = t.value || 'none', c = CASES[key];
          [P.x, P.y] = c.keep(P.x, P.y);
          if (c.strip) {
            p.polygon([[-3, -0.6], [3, -0.6], [3, 0.6], [-3, 0.6]], {color: 'accent', opacity: .12});
            p.hline(0.6, {color: 'accent', width: 1.8}); p.hline(-0.6, {color: 'accent', width: 1.8});
            p.arrow([1.05, 0.85], [1.5, 0.85], {color: 'accent', width: 1.6}); p.arrow([-1.05, 0.85], [-1.5, 0.85], {color: 'accent', width: 1.6});
            p.text(0, 0.85, '$D$ 向两边无限延伸', {color: 'accent'});
          } else p.path(ring, {close: true, fill: 'accent', fillOpacity: .12, color: 'accent', width: 1.8, dash: c.open ? '6 5' : null});
          // where f is constant: the picture of how fast it changes
          if (key === 'none') for (const v of [0.25, 0.5, 0.75]) p.circle([0, 0], Math.sqrt(v), {color: 'muted', width: 1, opacity: .5});
          if (key === 'bounded') for (const v of [0.25, 1, 2]) for (const x of [-Math.sqrt(v), Math.sqrt(v)]) p.segment([x, -0.6], [x, 0.6], {color: 'muted', width: 1, opacity: .5});
          if (key === 'closed') for (let k = 1; k <= 60; k++) p.circle([0, 0], 1 - 1 / (k * Math.PI), {color: 'muted', width: .8, opacity: .45});
          if (key === 'cont') p.segment([0, -1], [0, 1], {color: 'red', width: 2, dash: true});
          const d = delta(c, P.x, P.y, eps.value);
          p.circle([P.x, P.y], Math.max(d, 0.006), {color: d > 0.006 ? 'green' : 'red', width: 2});
          p.handle(P, {label: '$P$', constrain: c.keep});
        });
        K.note(() => {
          const key = t.value || 'none', c = CASES[key], e = eps.value;
          const head = `$f = ${c.tex}$，$\\varepsilon = ${K.fmt(e, 2)}$：在 $P$ 处 $\\delta$ 约为 ${dec(delta(c, P.x, P.y, e))}。`;
          if (key === 'none') return head + `$\\delta$ 随 $P$ 变，靠近边界时最小，在整个 $D$ 上最小约为 ${dec(lowest(key, e))}，但始终大于 0：取它，对 $D$ 中所有点都管用，这就是一致连续。`;
          const ds = c.probes.map(([x, y]) => dec(delta(c, x, y, e))).join('、');
          if (key === 'bounded') return head + `${c.where} 处的 $\\delta$ 约为 ${ds}（大约是 $\\varepsilon / 2x$），越往远处越小，下确界是 0：没有一个 $\\delta$ 对所有点都管用。`;
          if (key === 'closed') return head + `灰色圆圈是 $f = 0$ 的地方，越靠近边界挤得越密，$f$ 振荡得越快。${c.where} 处的 $\\delta$ 约为 ${ds}，下确界是 0。$f$ 在开圆盘上连续、有界，却不一致连续。`;
          return head + `$f$ 在红线 $x = 0$ 两侧分别是 0 和 1。${c.where} 处的 $\\delta$ 约为 ${ds}，正好是到红线的距离；$\\varepsilon < 1$ 时，红线旁边的点要多小的 $\\delta$ 都不够，下确界是 0。`;
        });
      },
    },
    {
      id: 'intermediate-value',
      title: '区域上连续函数的介值定理',
      caption: '拖动 P₁、P₂；滑块把 c 从 f(P₁) 移到 f(P₂)。在连通的 D 里，从 P₁ 走到 P₂ 的路上总会碰到 f = c 的点。',
      run: function (K) {
        const t = K.theorem({
          given: [
            {id: 'connected', label: '$D$ 是**区域**（连通）', off: '$D$ 分成不相连的两块', breaks: '这个反例里有些 $c$ 取不到'},
            {id: 'cont', label: '$f$ 在 $D$ 上**连续**', off: '$f$ 在 $x = 0$ 处跳跃', breaks: '这个反例里有些 $c$ 取不到'},
          ],
          then: '对 $f(P_1)$ 与 $f(P_2)$ 之间的每个 $c$，都有 $P_0 \\in D$ 使 $f(P_0) = c$',
        });
        const at = K.slider('$c$ 的位置', {min: 0.02, max: 0.98, step: 0.01, value: 0.5, digits: 2});   // 0 is f(P₁), 1 is f(P₂)
        const P1 = K.point(-0.65, 0.15), P2 = K.point(0.65, -0.15);
        const g = (x, y) => x + 0.3 * Math.sin(2 * y);
        const disk = (cx, r) => ({
          inside: (x, y) => (x - cx) ** 2 + y * y <= r * r,
          keep: (x, y) => { const d = Math.hypot(x - cx, y); return d > r ? [cx + (x - cx) * r / d, y * r / d] : [x, y]; },
          ring: K.linspace(0, 2 * Math.PI, 121).map(a => [cx + r * Math.cos(a), r * Math.sin(a)]),
        });
        const big = disk(0, 1.05), left = disk(-0.85, 0.5), right = disk(0.85, 0.5);
        // each case as pieces that are connected and on which f is continuous
        const CASES = {
          none: {pieces: [{inside: big.inside, f: g}], shapes: [big], keep: [big.keep, big.keep]},
          connected: {pieces: [{inside: left.inside, f: g}, {inside: right.inside, f: g}], shapes: [left, right], keep: [left.keep, right.keep]},
          cont: {pieces: [{inside: (x, y) => x < 0 && big.inside(x, y), f: (x, y) => g(x, y) - 0.6},
                          {inside: (x, y) => x >= 0 && big.inside(x, y), f: (x, y) => g(x, y) + 0.6}], shapes: [big], keep: [big.keep, big.keep], jump: true},
        };
        const value = (c, x, y) => { const q = c.pieces.find(q => q.inside(x, y)); return q ? q.f(x, y) : NaN; };
        // the values f takes on each piece, by sampling it closely enough to show the gap between them
        const ranges = new Map(), range = key => {
          if (!ranges.has(key)) ranges.set(key, CASES[key].pieces.map(q => {
            let lo = Infinity, hi = -Infinity;
            for (let i = 0; i <= 220; i++) for (let j = 0; j <= 220; j++) {
              const x = -1.1 + 2.2 * i / 220, y = -1.1 + 2.2 * j / 220;
              if (q.inside(x, y)) { const v = q.f(x, y); lo = Math.min(lo, v); hi = Math.max(hi, v); }
            }
            return [lo, hi];
          }));
          return ranges.get(key);
        };
        // points of the segment P₁P₂ where f = c: a change of sign that is a real root, not a jump or a stretch outside D
        const crossings = (c, level) => {
          const along = s => value(c, P1.x + (P2.x - P1.x) * s, P1.y + (P2.y - P1.y) * s) - level;
          return K.roots(along, 0, 1, 800).filter(s => Math.abs(along(s)) < 1e-6).map(s => [P1.x + (P2.x - P1.x) * s, P1.y + (P2.y - P1.y) * s]);
        };
        const target = c => { const f1 = value(c, P1.x, P1.y), f2 = value(c, P2.x, P2.y); return [f1, f2, f1 + at.value * (f2 - f1)]; };
        K.plane({x: [-1.5, 1.5], y: [-1.15, 1.15], equal: true}, p => {
          const key = t.value || 'none', c = CASES[key];
          [P1.x, P1.y] = c.keep[0](P1.x, P1.y); [P2.x, P2.y] = c.keep[1](P2.x, P2.y);
          const level = target(c)[2];
          for (const s of c.shapes) p.path(s.ring, {close: true, fill: 'accent', fillOpacity: .12, color: 'accent', width: 1.8});
          if (c.jump) p.segment([0, -1.05], [0, 1.05], {color: 'red', width: 2, dash: true});
          for (const q of c.pieces) p.contour((x, y) => q.inside(x, y) ? q.f(x, y) - level : NaN, {level: 0, color: 'blue', width: 2.2});
          p.segment([P1.x, P1.y], [P2.x, P2.y], {color: 'muted', width: 1.2, dash: '4 4'});
          for (const [x, y] of crossings(c, level)) p.point(x, y, {color: 'green', r: 5, label: '$P_0$'});
          p.handle(P1, {label: '$P_1$', constrain: c.keep[0]});
          p.handle(P2, {label: '$P_2$', constrain: c.keep[1]});
        });
        K.note(() => {
          const key = t.value || 'none', c = CASES[key], [f1, f2, level] = target(c), rs = range(key);
          const hit = crossings(c, level), taken = rs.some(([lo, hi]) => lo <= level && level <= hi);
          const head = `$f(P_1) = ${K.fmt(f1, 3)}$，$f(P_2) = ${K.fmt(f2, 3)}$，$c = ${K.fmt(level, 3)}$。`;
          const span = ([lo, hi]) => `$[${K.fmt(lo, 2)}, ${K.fmt(hi, 2)}]$`;
          if (key === 'none') return head + '蓝线是 $D$ 中 $f = c$ 的点。沿线段 $P_1P_2$，$f$ 连续地从 $f(P_1)$ 变到 $f(P_2)$，一定经过 $c$' +
            (hit.length ? `：在 $P_0 = (${K.fmt(hit[0][0], 2)}, ${K.fmt(hit[0][1], 2)})$ 处 $f(P_0) = ${K.fmt(value(c, hit[0][0], hit[0][1]), 3)}$。` : '。') +
            '$D$ 连通时，任意两点之间都有一条留在 $D$ 里的折线，证明就沿着它走。';
          if (key === 'connected') return head + `$D$ 是不相连的两块：左边 $f$ 的值约在 ${span(rs[0])}，右边约在 ${span(rs[1])}。` + (taken
            ? '这个 $c$ 在其中一块的值里，取得到。把 $c$ 调进两段之间的空档试试。'
            : '$c$ 落在两段之间的空档里，$D$ 中**没有**一点取到它：线段 $P_1P_2$ 上 $f = c$ 的点在两块之间，不属于 $D$。');
          return head + `$D$ 连通，但 $f$ 在红线 $x = 0$ 处跳跃：左侧的值约在 ${span(rs[0])}，右侧约在 ${span(rs[1])}。` + (taken
            ? '这个 $c$ 有点取到。把 $c$ 调进跳过的那一段试试。'
            : '$c$ 正好被跳过，$D$ 中**没有**一点取到它。');
        });
      },
    },
    {
      id: 'iterated-limits',
      title: '重极限与累次极限',
      caption: '先固定一个变量取极限，再让它趋于 0。拖动 s、换个次序：条件不满足时，两种次序可能得到不同的值，甚至不存在。',
      run: function (K) {
        const t = K.theorem({
          given: [
            {id: 'double', label: '**重极限** $\\lim\\limits_{(x, y) \\to (0, 0)} f(x, y)$ 存在', off: '重极限不存在', breaks: '这个反例里两种次序的累次极限不相等'},
            {id: 'inner', label: '对每个 $x \\ne 0$，$\\varphi(x) = \\lim\\limits_{y \\to 0} f(x, y)$ 存在', off: '$\\lim\\limits_{y \\to 0} f(x, y)$ 不存在',
             breaks: '这个反例里 $\\lim\\limits_{x \\to 0} \\varphi(x)$ 无从谈起'},
          ],
          then: '$\\lim\\limits_{x \\to 0} \\varphi(x)$ 存在，并且等于重极限',
        });
        const order = K.choice('次序', [{label: '先 $y \\to 0$，再 $x \\to 0$', value: 'yx'}, {label: '先 $x \\to 0$，再 $y \\to 0$', value: 'xy'}], 'yx');
        const s = K.slider('固定的变量 $s$', {min: 0.05, max: 1, step: 0.01, value: 0.6, digits: 2, play: true, seconds: 6});
        // inner: the limit of the first step as a function of s, for each order; limit: the second step. f is left
        // undefined where its formula is (the origin, y = 0 for x sin(1/y)), which no limit here looks at.
        const CASES = {
          none: {f: (x, y) => x * x + y, tex: 'x^2 + y', inner: {yx: v => v * v, xy: v => v}, limit: {yx: 0, xy: 0}},
          double: {f: (x, y) => (x * x - y * y) / (x * x + y * y), tex: '\\dfrac{x^2 - y^2}{x^2 + y^2}', inner: {yx: () => 1, xy: () => -1}, limit: {yx: 1, xy: -1}},
          inner: {f: (x, y) => x * Math.sin(1 / y), tex: 'x \\sin\\dfrac{1}{y}', inner: {yx: null, xy: () => 0}, limit: {yx: null, xy: 0}},
        };
        const F = (key, o, v, u) => o === 'yx' ? CASES[key].f(v, u) : CASES[key].f(u, v);   // the fixed variable is v, u → 0
        const tex = v => {
          const a = Math.abs(v);
          if (a === 0 || (a >= 1e-3 && a < 1e6)) return K.fmt(v, 4);
          let e = Math.floor(Math.log10(a)), m = v / 10 ** e;
          if (Math.abs(+m.toFixed(2)) >= 10) { m /= 10; e += 1; }
          return `${K.fmt(m, 2)} \\times 10^{${e}}`;
        };
        K.plane({x: [-1, 1], y: [-1.3, 1.6], height: 280}, p => {
          const key = t.value || 'none', o = order.value, v = s.value, inner = CASES[key].inner[o];
          for (const w of [1, 0.7, 0.45, 0.25, 0.12]) p.fn(u => F(key, o, w, u), {color: 'faint', width: 1.1});
          p.fn(u => F(key, o, v, u), {color: 'blue', width: 2.4});
          if (inner) p.point(0, inner(v), {color: 'green', r: 5, label: `极限 $${K.fmt(inner(v), 3)}$`});
          else { p.segment([0, -v], [0, v], {color: 'red', width: 3}); p.text(0.04, v + 0.14, '没有极限', {color: 'red', anchor: 'left'}); }
          p.text(0.97, -1.12, o === 'yx' ? '$y$（固定 $x = s$）' : '$x$（固定 $y = s$）', {anchor: 'right', color: 'muted'});
        });
        K.plane({x: [0, 1], y: [-1.3, 1.3], height: 170}, p => {
          const key = t.value || 'none', o = order.value, c = CASES[key], inner = c.inner[o];
          if (inner) {
            p.fn(inner, {domain: [0.001, 1], color: 'green', width: 2.4});
            p.point(s.value, inner(s.value), {color: 'blue', r: 4.5});
            p.point(0, c.limit[o], {hollow: true, color: 'green', label: `$s \\to 0$ 时趋于 $${K.fmt(c.limit[o])}$`});
          } else p.text(0.5, 0.2, `内层极限不存在，没有 $\\varphi(s)$ 可画`, {color: 'red'});
          p.text(0.97, -1.05, o === 'yx' ? '$\\varphi(s)$，$s$ 是 $x$' : '$\\psi(s)$，$s$ 是 $y$', {anchor: 'right', color: 'muted'});
        });
        K.note(() => {
          const key = t.value || 'none', o = order.value, c = CASES[key], v = s.value, inner = c.inner[o];
          const a = o === 'yx' ? 'y' : 'x', b = o === 'yx' ? 'x' : 'y', name = o === 'yx' ? '\\varphi' : '\\psi';
          const first = `$f = ${c.tex}$。先固定 $${b} = s$，让 $${a} \\to 0$：` + (inner
            ? `得到 $${name}(s) = ${K.fmt(inner(v), 3)}$（$s = ${K.fmt(v, 2)}$ 时，$${a} = 10^{-6}$ 处 $f = ${tex(F(key, o, v, 1e-6))}$）。再让 $s \\to 0$，得到 $${K.fmt(c.limit[o])}$。`
            : `$f = s\\sin\\dfrac{1}{${a}}$ 在 $-s$ 与 $s$ 之间无限振荡（$${a} = \\dfrac{1}{2k\\pi + \\pi/2}$ 处是 $s$，$${a} = \\dfrac{1}{2k\\pi + 3\\pi/2}$ 处是 $-s$），这一层的极限不存在，这个次序的累次极限也就不存在。`);
          if (key === 'none') return first + '重极限也是 0（$|f| \\le x^2 + |y| \\to 0$），两者相等，这正是定理说的。换个次序也一样。';
          if (key === 'double') return first + `另一种次序得到 $${K.fmt(c.limit[o === 'yx' ? 'xy' : 'yx'])}$。两种次序不相等，所以重极限不存在：沿 $x$ 轴 $f \\equiv 1$，沿 $y$ 轴 $f \\equiv -1$。没有重极限，累次极限代表不了它。`;
          return first + (o === 'yx'
            ? '可重极限存在：$\\left|x \\sin\\dfrac{1}{y}\\right| \\le |x| \\to 0$。缺了内层极限这个条件，定理就说不上话。换个次序看看。'
            : '这个次序的内层极限存在，累次极限 0 正好等于重极限：同一个函数，定理对内层极限存在的那个次序成立。');
        });
      },
    },
  ],
};
