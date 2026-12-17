/* Hobby spline for pen strokes (see INK_SOURCES.md).
 * This is our spline implementation; the GoodNotes runtime fitter is unverified.
 *
 * 算法出处：J. Hobby, "Smooth, easy to compute interpolating splines",
 * Discrete & Computational Geometry 1 (1986) 123–140；实现细节对照
 * METAFONT: The program（参照 JLDiaz 的 Python 移植）。
 *
 * 与弦长 Catmull-Rom 的区别：CR 只保证切线连续，Hobby 求解每点最优
 * 「离角 θ」（三对角线性系统，端点 curl 条件），使相邻段 mock-curvature
 * 匹配——转角处的圆滑度是手感差异的主来源。
 *
 * 输入点列为像素坐标（开放路径，手写笔迹场景）；返回每段的贝塞尔控制点。
 */
export function hobbySegments(points, opts = {}) {
  // Pressure-only samples must not introduce zero-length chords in the solver.
  points = points.filter(p => Number.isFinite(p.x) && Number.isFinite(p.y))
    .reduce((out, p) => {
      if (out.length && Math.hypot(p.x - out.at(-1).x, p.y - out.at(-1).y) < 1e-7) out[out.length - 1] = p;
      else out.push(p);
      return out;
    }, []);
  const n = points.length;
  if (n < 2) return [];
  if (n === 2) {
    const [a, b] = points;
    const c1 = { x: a.x + (b.x - a.x) / 3, y: a.y + (b.y - a.y) / 3 };
    return [{ c1, c2: { x: a.x + 2 * (b.x - a.x) / 3, y: a.y + 2 * (b.y - a.y) / 3 }, p: b }];
  }
  const tension = opts.tension ?? 1;
  const curlB = opts.curl ?? 1, curlE = opts.curlEnd ?? opts.curl ?? 1;
  if (![tension, curlB, curlE].every(Number.isFinite) || tension <= 0 || curlB < 0 || curlE < 0) {
    throw new RangeError('Invalid Hobby tension/curl');
  }
  const alpha = Array(n).fill(1 / tension), beta = Array(n).fill(1 / tension);

  // 距离与转角 ξ（开放路径端点 ξ=0）
  const dAnt = new Array(n).fill(0), dPost = new Array(n).fill(0), xi = new Array(n).fill(0);
  const chord = i => ({ x: points[i + 1].x - points[i].x, y: points[i + 1].y - points[i].y });
  const arg = (x, y) => Math.atan2(y, x);
  const wrap = a => { while (a > Math.PI) a -= 2 * Math.PI; while (a < -Math.PI) a += 2 * Math.PI; return a; };
  for (let k = 0; k < n - 1; k++) dPost[k] = Math.hypot(chord(k).x, chord(k).y);
  for (let k = 1; k < n; k++) dAnt[k] = dPost[k - 1];
  for (let k = 1; k < n - 1; k++) {
    const post = chord(k), ant = chord(k - 1);
    xi[k] = wrap(arg(post.x, post.y) - arg(ant.x, ant.y));
  }

  // 三对角系统：A·θ_{k-1} + (B+C)·θ_k + D·θ_{k+1} = R，内点 k=1..n-2
  const A = new Array(n).fill(0), B = new Array(n).fill(0), C = new Array(n).fill(0),
        D = new Array(n).fill(0), R = new Array(n).fill(0);
  { // 首方程（curl）
    const xi0 = alpha[0] * alpha[0] * curlB / (beta[1] * beta[1]);
    C[0] = xi0 * alpha[0] + 3 - beta[1];
    D[0] = (3 - alpha[0]) * xi0 + beta[1];
    R[0] = -D[0] * xi[1];
  }
  for (let k = 1; k <= n - 2; k++) {
    A[k] = alpha[k - 1] / (beta[k] * beta[k] * dAnt[k]);
    B[k] = (3 - alpha[k - 1]) / (beta[k] * beta[k] * dAnt[k]);
    C[k] = (3 - beta[k + 1]) / (alpha[k] * alpha[k] * dPost[k]);
    D[k] = beta[k + 1] / (alpha[k] * alpha[k] * dPost[k]);
    R[k] = -B[k] * xi[k] - D[k] * xi[k + 1];
  }
  { // 末方程（curl）
    const xin = beta[n - 1] * beta[n - 1] * curlE / (alpha[n - 2] * alpha[n - 2]);
    A[n - 1] = (3 - beta[n - 1]) * xin + alpha[n - 2];
    B[n - 1] = beta[n - 1] * xin + 3 - alpha[n - 2];
    R[n - 1] = 0;
  }

  // Thomas（追赶法）解三对角
  const theta = new Array(n).fill(0);
  {
    const cp = new Array(n).fill(0), dq = new Array(n).fill(0);
    cp[0] = D[0] / (B[0] + C[0]); dq[0] = R[0] / (B[0] + C[0]);
    for (let k = 1; k < n; k++) {
      const den = B[k] + C[k] - A[k] * cp[k - 1];
      cp[k] = (k === n - 1 ? 0 : D[k]) / den;
      dq[k] = (R[k] - A[k] * dq[k - 1]) / den;
    }
    theta[n - 1] = dq[n - 1];
    for (let k = n - 2; k >= 0; k--) theta[k] = dq[k] - cp[k] * theta[k + 1];
  }
  const phi = new Array(n).fill(0);
  for (let k = 0; k < n; k++) phi[k] = -theta[k] - xi[k];

  // 速度函数 f 与控制点
  const SQ2 = Math.SQRT2;
  const vel = (t, p) => {
    const num = 2 + SQ2 * (Math.sin(t) - Math.sin(p) / 16) * (Math.sin(p) - Math.sin(t) / 16) * (Math.cos(t) - Math.cos(p));
    const den = 3 * (1 + 0.5 * (Math.sqrt(5) - 1) * Math.cos(t) + 0.5 * (3 - Math.sqrt(5)) * Math.cos(p));
    return num / den;
  };
  const segs = [];
  for (let k = 0; k < n - 1; k++) {
    const z0 = points[k], z1 = points[k + 1];
    const t = theta[k], p = phi[k + 1];
    const dx = z1.x - z0.x, dy = z1.y - z0.y;
    const fr = vel(t, p) * alpha[k], fs = vel(p, t) * beta[k + 1];
    // u = z0 + e^{iθ}·(z1−z0)·f(θ,φ)·α ；e^{iθ}·(dx,dy) = (dx·cosθ − dy·sinθ, dx·sinθ + dy·cosθ)
    const segment = {
      c1: { x: z0.x + (dx * Math.cos(t) - dy * Math.sin(t)) * fr, y: z0.y + (dx * Math.sin(t) + dy * Math.cos(t)) * fr },
      // v = z1 − e^{−iφ}·(z1−z0)·f(φ,θ)·β
      c2: { x: z1.x - (dx * Math.cos(p) + dy * Math.sin(p)) * fs, y: z1.y - (-dx * Math.sin(p) + dy * Math.cos(p)) * fs },
      p: z1,
    };
    // Near-singular angle systems have a deterministic straight-segment fallback.
    if (![segment.c1.x, segment.c1.y, segment.c2.x, segment.c2.y].every(Number.isFinite)) {
      segment.c1 = {x: z0.x + dx / 3, y: z0.y + dy / 3};
      segment.c2 = {x: z0.x + 2 * dx / 3, y: z0.y + 2 * dy / 3};
    }
    segs.push(segment);
  }
  return segs;
}
