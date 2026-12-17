import {getStroke, getStrokeOutlinePoints} from '../../vendor/perfect-freehand/index.mjs';
import {hobbySegments} from './hobby.mjs';

export const HOBBY_RENDERER = 'hobby-v1';
const distance = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
const mix = (a, b) => ({x: (a.x + b.x) / 2, y: (a.y + b.y) / 2});
const svgPath = points => points.length ? `M${points.map(p => p.map(v => v.toFixed(2)).join(',')).join(' L')} Z` : '';

// Work in a fixed page space, independent of CSS size, crop offset and DPR.
export function hobbyCenterline(stroke, height) {
  const knots = [];
  for (const point of stroke.points) {
    const p = {x: point.x * 1000, y: point.y * height, pressure: point.pressure};
    if (knots.length && distance(p, knots.at(-1)) < 1e-7) knots[knots.length - 1] = p;
    else knots.push(p);
  }
  if (knots.length < 2) return knots;
  const center = [knots[0]];
  const segments = hobbySegments(knots);
  for (let i = 0; i < segments.length; i++) {
    const a = knots[i], b = knots[i + 1], segment = segments[i], chord = distance(a, b);
    // Bound handles at sharp reversals / uneven sample spacing to avoid loops.
    const bounded = (p, origin) => {
      const d = distance(p, origin), scale = d > chord ? chord / d : 1;
      return {x: origin.x + (p.x - origin.x) * scale, y: origin.y + (p.y - origin.y) * scale};
    };
    const append = (p0, p1, p2, p3, t0, t1, depth = 0) => {
      const dx = p3.x - p0.x, dy = p3.y - p0.y, len = Math.hypot(dx, dy);
      const deviation = p => len ? Math.abs(dx * (p.y - p0.y) - dy * (p.x - p0.x)) / len : distance(p, p0);
      const excess = distance(p0, p1) + distance(p1, p2) + distance(p2, p3) - len;
      if (depth >= 8 || (Math.max(deviation(p1), deviation(p2)) <= .2 && excess <= .2)) {
        center.push({x: p3.x, y: p3.y, pressure: t1 === 1 ? b.pressure : a.pressure + (b.pressure - a.pressure) * t1});
        return;
      }
      const ab = mix(p0, p1), bc = mix(p1, p2), cd = mix(p2, p3);
      const abc = mix(ab, bc), bcd = mix(bc, cd), middle = mix(abc, bcd), tm = (t0 + t1) / 2;
      append(p0, ab, abc, middle, t0, tm, depth + 1);
      append(middle, bcd, cd, p3, tm, t1, depth + 1);
    };
    append(a, bounded(segment.c1, a), bounded(segment.c2, b), b, 0, 1);
  }
  return center;
}

export function strokeGeometry(stroke, height, complete = true) {
  const size = stroke.width * Math.min(1000, height);
  const options = {size, thinning: stroke.tool === 'pen' ? .6 : 0, smoothing: .55,
    streamline: .35, simulatePressure: false, last: complete};
  if (stroke.renderer !== HOBBY_RENDERER) {
    const raw = stroke.points.map(p => [p.x * 1000, p.y * height, p.pressure]);
    return {path: svgPath(getStroke(raw, options)), center: null};
  }
  const center = hobbyCenterline(stroke, height);
  // Use only the pressure outline stage: no second centerline smoothing/fitting.
  let runningLength = 0;
  const samples = center.map((p, i) => {
    const previous = center[i - 1] || p, length = distance(previous, p);
    runningLength += length;
    return {point: [p.x, p.y], pressure: p.pressure, distance: length, runningLength,
      vector: length ? [(previous.x - p.x) / length, (previous.y - p.y) / length] : [0, 0]};
  });
  if (samples.length > 1) samples[0].vector = samples[1].vector;
  // A completed Hobby centerline has the same caps in preview and replay.
  const path = svgPath(getStrokeOutlinePoints(samples, {...options, last: true}));
  return {path, center};
}
