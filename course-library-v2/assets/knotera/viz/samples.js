/* Six visualisations written by hand against the kit: what a good one looks like, the gallery's content, and later
   the examples a model is shown. Each `run` is an ordinary function of K; its source is what runs in the sandbox. */
window.KnoteraVizSamples = [
  {
    id: 'epsilon-n',
    title: '数列极限的 ε-N 定义',
    caption: '拖动 ε：带子变窄，N 就得往后挪；收敛的数列总能找到 N，不收敛的找不到。',
    run: function (K) {
      const kind = K.choice('数列', [{label: '$a_n = 1 + (-1)^n\\dfrac{1.5}{n}$', value: 'conv'}, {label: '$a_n = (-1)^n + \\dfrac{1}{n}$', value: 'div'}], 'conv');
      const eps = K.slider('$\\varepsilon$', {min: 0.03, max: 0.8, value: 0.3, step: 0.01, digits: 2});
      const L = 1, LAST = 80;
      const a = n => kind.value === 'conv' ? 1 + (-1) ** n * 1.5 / n : (-1) ** n + 1 / n;
      // the smallest N after which every term (as far as we look) stays within ε of L
      const findN = () => {
        for (let N = 0; N <= LAST; N++) {
          let ok = true;
          for (let n = N + 1; n <= 400 && ok; n++) ok = Math.abs(a(n) - L) < eps.value;
          if (ok) return N;
        }
        return null;
      };
      K.plane({x: [0, LAST + 1], y: [-1.4, 2.8], height: 320, xlabel: '$n$', ylabel: '$a_n$'}, p => {
        const N = findN();
        p.hband(L - eps.value, L + eps.value, {color: 'accent', opacity: .16});
        p.hline(L + eps.value, {color: 'accent', dash: true, width: 1});
        p.hline(L - eps.value, {color: 'accent', dash: true, width: 1});
        p.hline(L, {color: 'accent', width: 1.4, label: '$L = 1$'});
        if (N !== null) p.vline(N + 0.5, {color: 'green', dash: '3 4', label: `$N = ${N}$`});
        for (let n = 1; n <= LAST; n++) {
          const inside = Math.abs(a(n) - L) < eps.value;
          p.point(n, a(n), {r: 3.2, color: N !== null && n > N ? 'green' : inside ? 'muted' : 'red'});
        }
      });
      K.note(() => {
        const N = findN();
        return N === null
          ? `取 $L = 1$、$\\varepsilon = ${K.fmt(eps.value, 2)}$：无论 $N$ 取多大，后面总有项（红点）跑出带子，所以 $a_n$ 不以 1 为极限。`
          : `$\\varepsilon = ${K.fmt(eps.value, 2)}$ 时取 $N = ${N}$：从第 $${N + 1}$ 项起每一项都满足 $|a_n - 1| < \\varepsilon$（绿点）。` +
            '$\\varepsilon$ 越小，$N$ 越大；但对每个 $\\varepsilon$ 都**存在**这样的 $N$ —— 这就是 $\\lim a_n = 1$。';
      });
    },
  },
  {
    id: 'uniform-convergence',
    title: '逐点收敛与一致收敛：$f_n(x) = x^n$',
    caption: '在 [0, 1) 上 xⁿ 逐点趋于 0，但总有一段曲线留在 ε 带子外；换成 [0, 0.8]，整条曲线会一起进带子。拖动橙点看单个点要多大的 n。',
    run: function (K) {
      const where = K.choice('区间', [{label: '$[0, 1)$', value: 1}, {label: '$[0, 0.8]$', value: 0.8}], 1);
      const n = K.slider('$n$', {min: 1, max: 60, step: 1, value: 4, play: true, seconds: 6});
      const eps = K.slider('$\\varepsilon$', {min: 0.05, max: 0.5, value: 0.2, step: 0.01, digits: 2});
      const x0 = K.point(0.7, 0);
      K.plane({x: [0, 1.04], y: [-0.12, 1.08], height: 320, xlabel: '$x$'}, p => {
        const b = where.value, open = b === 1, f = x => x ** n.value;
        p.vband(b, 1.1, {color: 'muted', opacity: open ? 0 : .08});
        p.area(eps.value, -eps.value, {domain: [0, b], color: 'accent', opacity: .16});
        p.hline(0, {color: 'accent', width: 1.4, label: '极限 $f(x) = 0$'});
        p.fn(f, {domain: [0, b], color: 'blue', width: 2.4});
        // the part of the graph outside the band
        const out = eps.value ** (1 / n.value);
        if (out < b) p.fn(f, {domain: [out, b], color: 'red', width: 3});
        if (open) p.point(1, 1, {hollow: true, color: 'blue'});
        // one point x0: how far n must go there
        const x = Math.min(x0.x, b - 1e-9), need = x <= 0 ? 1 : Math.max(1, Math.ceil(Math.log(eps.value) / Math.log(x)));
        p.vline(x, {color: 'orange', dash: '3 4', width: 1});
        p.point(x, f(x), {color: f(x) < eps.value ? 'green' : 'red', label: `$n \\geq ${need}$ 时进带子`});
        p.handle(x0, {color: 'orange', constrain: (px) => [Math.max(0, Math.min(b - 1e-3, px)), 0]});
      });
      K.note(() => {
        const b = where.value, sup = b === 1 ? 1 : b ** n.value;
        return b === 1
          ? `$\\sup_{[0,1)} |x^n - 0| = 1$，对任何 $n$ 都不变：曲线在 $x = \\varepsilon^{1/n} = ${K.fmt(eps.value ** (1 / n.value), 3)}$ 右边（红色）总留在带子外，**不一致收敛**。` +
            '可每个固定的点（橙色）只要 $n$ 够大就进带子 —— **逐点收敛**，只是越靠近 1 需要的 $n$ 越大，没有一个对所有点都管用的 $N$。'
          : `$\\sup_{[0,0.8]} |x^n| = 0.8^n = ${K.fmt(sup, 4)}$` + (sup < eps.value ? '，已小于 $\\varepsilon$：整条曲线都在带子里。' : '。') +
            `当 $n > \\ln\\varepsilon / \\ln 0.8 \\approx ${K.fmt(Math.log(eps.value) / Math.log(0.8), 1)}$ 时所有点一起进带子，**一致收敛**。`;
      });
    },
  },
  {
    id: 'mean-value',
    title: '拉格朗日中值定理',
    caption: '拖动 A、B：总有一点的切线和割线 AB 平行。换成有尖点的函数，条件不满足时这样的点可能不存在。',
    run: function (K) {
      const which = K.choice('函数', [{label: '光滑的 $f$', value: 'smooth'}, {label: '$f(x) = 0.8|x| - 1$（0 处不可导）', value: 'kink'}], 'smooth');
      const f = x => which.value === 'smooth' ? 0.12 * x ** 3 - 0.9 * x + 0.45 * Math.sin(2 * x) : 0.8 * Math.abs(x) - 1;
      const df = x => which.value === 'smooth' ? 0.36 * x ** 2 - 0.9 + 0.9 * Math.cos(2 * x) : 0.8 * Math.sign(x);
      const A = K.point(-2.4, 0), B = K.point(2.1, 0);
      const onCurve = x => [x, f(x)];
      K.plane({x: [-3.4, 3.4], y: [-2.6, 2.6], height: 340}, p => {
        A.y = f(A.x); B.y = f(B.x);
        const a = Math.min(A.x, B.x), b = Math.max(A.x, B.x), k = (f(b) - f(a)) / (b - a || 1e-9);
        p.fn(f, {color: 'blue', width: 2.4});
        p.line([a, f(a)], [b, f(b)], {color: 'accent', width: 1, opacity: .45});
        p.segment([a, f(a)], [b, f(b)], {color: 'accent', width: 2.6});
        // ξ in (a, b) where f'(ξ) = k — a sign change of f' − k that is a real root, not a jump
        const xis = K.roots(x => df(x) - k, a + 1e-6, b - 1e-6, 600).filter(x => Math.abs(df(x) - k) < 1e-4);
        for (const xi of xis) {
          p.segment([xi - 0.9, f(xi) - 0.9 * k], [xi + 0.9, f(xi) + 0.9 * k], {color: 'green', width: 2});
          p.segment([xi, 0], [xi, f(xi)], {color: 'green', dash: '2 4', width: 1});
          p.point(xi, f(xi), {color: 'green', label: '$\\xi$'});
        }
        p.handle(A, {constrain: onCurve, label: '$A$'});
        p.handle(B, {constrain: onCurve, label: '$B$'});
      });
      K.note(() => {
        const a = Math.min(A.x, B.x), b = Math.max(A.x, B.x), k = (f(b) - f(a)) / (b - a || 1e-9);
        const xis = K.roots(x => df(x) - k, a + 1e-6, b - 1e-6, 600).filter(x => Math.abs(df(x) - k) < 1e-4);
        const head = `割线斜率 $\\dfrac{f(b) - f(a)}{b - a} = ${K.fmt(k, 3)}$。`;
        if (xis.length) return head + `在 $(a, b)$ 内有 ${xis.length} 个点 $\\xi$ 使 $f'(\\xi)$ 等于它：` + xis.map(x => `$\\xi \\approx ${K.fmt(x, 2)}$`).join('，') + '。';
        return head + (which.value === 'kink' && a < 0 && b > 0
          ? '找不到 $\\xi$：$f$ 在 $x = 0$ 不可导，定理要求的「在 $(a, b)$ 内可导」不成立，结论也就不保证了。'
          : '在这个区间里没有找到 $\\xi$。');
      });
    },
  },
  {
    id: 'partials-not-differentiable',
    title: '偏导数存在，却不可微：$f(x, y) = \\dfrac{xy}{x^2 + y^2}$',
    caption: '拖动曲面旋转。两条坐标轴上 f 恒为 0，所以两个偏导数都是 0；可沿别的方向走到原点，f 停在别的高度上。',
    run: function (K) {
      const theta = K.slider('方向 $\\theta$', {min: 0, max: Math.PI, value: 0.6, step: 0.01, format: v => (v / Math.PI).toFixed(2) + 'π', play: true, seconds: 8});
      const plane = K.toggle('显示 $z = 0$（若可微，它就是切平面）', false);
      K.space({x: [-1, 1], y: [-1, 1], z: [-0.6, 0.6], height: 380, yaw: 0.4, pitch: 0.35, zscale: 0.7}, s => {
        // the surface in polar form: its height depends only on the direction, sin φ cos φ
        s.patch((r, phi) => [r * Math.cos(phi), r * Math.sin(phi), Math.sin(phi) * Math.cos(phi)], [0.02, 1], [0, 2 * Math.PI],
                {n: 18, m: 72, color: 'blue', opacity: .85});
        if (plane.value) s.patch((u, v) => [u, v, 0], [-1, 1], [-1, 1], {n: 1, color: 'accent', opacity: .28, mesh: false});
        s.curve(t => [t, 0, 0], [-1, 1], {color: 'green', width: 3});
        s.curve(t => [0, t, 0], [-1, 1], {color: 'green', width: 3});
        const c = Math.cos(theta.value), d = Math.sin(theta.value), h = c * d;
        s.curve(t => [t * c, t * d, h], [0.02, 1], {color: 'accent', width: 3.4});
        s.curve(t => [t * c, t * d, h], [-1, -0.02], {color: 'accent', width: 3.4});
        s.point([0, 0, h], {color: 'accent', r: 4});
        s.point([0, 0, 0], {color: 'red', r: 5, label: '$f(0,0) = 0$'});
      });
      K.note(() => {
        const h = Math.cos(theta.value) * Math.sin(theta.value);
        return '绿线：在 $x$ 轴、$y$ 轴上 $f \\equiv 0$，所以 $f_x(0,0) = f_y(0,0) = 0$，**偏导数存在**。' +
          `橙线：沿方向 $\\theta$ 走向原点，$f$ 恒等于 $\\sin\\theta\\cos\\theta = ${K.fmt(h, 3)}$，而 $f(0,0) = 0$。` +
          '不同方向的极限不同，$f$ 在原点**不连续**，因而不可微 —— 偏导数只看两条轴，管不了其他方向。';
      });
    },
  },
  {
    id: 'picard',
    title: '毕卡逐次逼近：$y\' = y,\\ y(0) = 1$',
    caption: '一步一步看：每次把上一条近似代进积分方程，得到的新曲线更贴近真解 eˣ，而且先在 x = 0 附近贴上。',
    run: function (K) {
      const f = (x, y) => y, x0 = 0, y0 = 1, X = K.linspace(-2, 2, 401);
      // φ_{k+1}(x) = y0 + ∫_{x0}^{x} f(t, φ_k(t)) dt, by the trapezoid rule on the grid
      const iterates = [X.map(() => y0)];
      for (let k = 0; k < 7; k++) {
        const prev = iterates[k], next = X.map(() => 0), mid = X.indexOf(X.reduce((b, x) => Math.abs(x - x0) < Math.abs(b - x0) ? x : b));
        next[mid] = y0;
        for (let i = mid + 1; i < X.length; i++) next[i] = next[i - 1] + (X[i] - X[i - 1]) * (f(X[i - 1], prev[i - 1]) + f(X[i], prev[i])) / 2;
        for (let i = mid - 1; i >= 0; i--) next[i] = next[i + 1] - (X[i + 1] - X[i]) * (f(X[i + 1], prev[i + 1]) + f(X[i], prev[i])) / 2;
        iterates.push(next);
      }
      const names = ['$\\varphi_0(x) = 1$', '$\\varphi_1(x) = 1 + x$', '$\\varphi_2(x) = 1 + x + \\dfrac{x^2}{2}$', '$\\varphi_3(x) = 1 + x + \\dfrac{x^2}{2} + \\dfrac{x^3}{6}$'];
      const step = K.steps(iterates.map((_, k) => (names[k] || `$\\varphi_{${k}}$`) + (k ? `：把 $\\varphi_{${k - 1}}$ 代入 $y_0 + \\int_0^x f(t, \\varphi_{${k - 1}}(t))\\,dt$` : '：从初值出发')));
      const field = K.toggle('方向场', true);
      K.plane({x: [-2, 2], y: [-0.5, 7.5], height: 340, xlabel: '$x$', ylabel: '$y$'}, p => {
        if (field.value) p.field((x, y) => [1, f(x, y)], {n: 18, opacity: .45});
        p.fn(Math.exp, {color: 'ink', dash: true, width: 1.6, label: '真解 $e^x$', labelAt: 1.75});
        const k = step.value;
        for (let j = 0; j < k; j++) p.path(X.map((x, i) => [x, iterates[j][i]]), {color: 'muted', width: 1.2, opacity: .5});
        p.path(X.map((x, i) => [x, iterates[k][i]]), {color: 'accent', width: 3});
        p.point(x0, y0, {color: 'red', label: '$(0, 1)$'});
      });
      K.note(() => {
        const k = step.value, err = r => Math.max(...X.map((x, i) => Math.abs(x) <= r ? Math.abs(iterates[k][i] - Math.exp(x)) : 0));
        return `与真解的最大误差：在 $|x| \\le 0.5$ 上 ${K.fmt(err(0.5), 4)}，在 $|x| \\le 2$ 上 ${K.fmt(err(2), 3)}。` +
          '误差约为 $|x|^{k+1}/(k+1)!$ 这一量级：离 $x_0$ 越近收敛越快，这也是毕卡定理先在 $x_0$ 附近一个小区间上给出解的原因。';
      });
    },
  },
  {
    id: 'differentiability-map',
    title: '二元函数在一点：可微与其他性质的关系',
    caption: '实线箭头是能推出的，红色虚线是推不出的。点箭头看证明要点或反例。',
    run: function (K) {
      K.graph({
        nodes: [
          {id: 'c1', label: '偏导数在该点**连续**', note: '$f_x, f_y$ 在点的某邻域内存在，并在该点连续。'},
          {id: 'diff', label: '**可微**', note: '$\\Delta f = A\\,\\Delta x + B\\,\\Delta y + o(\\rho)$，$\\rho = \\sqrt{\\Delta x^2 + \\Delta y^2}$。'},
          {id: 'partial', label: '偏导数存在', note: '只要求沿 $x$、$y$ 两条轴的变化率存在。'},
          {id: 'cont', label: '连续', note: '$\\lim_{(x,y)\\to(x_0,y_0)} f(x,y) = f(x_0,y_0)$，沿任何路径。'},
          {id: 'dir', label: '各方向导数存在', note: '沿每条射线的单侧变化率都存在。'},
        ],
        edges: [
          {from: 'c1', to: 'diff', kind: 'implies', note: '**偏导数连续 ⇒ 可微**：对 $\\Delta f$ 分两步各用一元中值定理，偏导数的连续性保证余项是 $o(\\rho)$。'},
          {from: 'diff', to: 'cont', kind: 'implies', note: '**可微 ⇒ 连续**：$\\Delta f = A\\Delta x + B\\Delta y + o(\\rho) \\to 0$。'},
          {from: 'diff', to: 'partial', kind: 'implies', note: '**可微 ⇒ 偏导数存在**，且 $f_x = A$、$f_y = B$。'},
          {from: 'diff', to: 'dir', kind: 'implies', note: '**可微 ⇒ 各方向导数存在**：$\\dfrac{\\partial f}{\\partial l} = f_x\\cos\\alpha + f_y\\sin\\alpha$。'},
          {from: 'diff', to: 'c1', kind: 'not', note: '**可微 ⇏ 偏导数连续**。反例：$f = (x^2 + y^2)\\sin\\dfrac{1}{\\sqrt{x^2 + y^2}}$，$f(0,0) = 0$。它在原点可微，但偏导数在原点附近振荡，不连续。'},
          {from: 'partial', to: 'cont', kind: 'not', note: '**偏导数存在 ⇏ 连续**。反例：$f = \\dfrac{xy}{x^2 + y^2}$，$f(0,0) = 0$。两个偏导数都是 0，可沿 $y = kx$ 趋于原点时 $f \\to \\dfrac{k}{1 + k^2}$。'},
          {from: 'dir', to: 'cont', kind: 'not', note: '**各方向导数存在 ⇏ 连续**。反例：$f = \\dfrac{x^2 y}{x^4 + y^2}$，$f(0,0) = 0$。每个方向导数都存在，但沿抛物线 $y = x^2$ 趋于原点时 $f \\to \\dfrac12$。'},
          {from: 'cont', to: 'partial', kind: 'not', note: '**连续 ⇏ 偏导数存在**。反例：$f = \\sqrt{x^2 + y^2}$，在原点连续，但沿 $x$ 轴是 $|x|$，偏导数不存在。'},
          {from: 'partial', to: 'diff', kind: 'not', label: '加上连续也不行', note: '**连续且偏导数存在 ⇏ 可微**。反例：$f = \\sqrt{|xy|}$。它连续，$f_x = f_y = 0$，但沿 $y = x$ 有 $\\Delta f = |\\Delta x|$，不是 $o(\\rho)$。'},
        ],
      });
    },
  },
];
