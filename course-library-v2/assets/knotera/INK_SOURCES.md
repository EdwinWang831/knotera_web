# Handwriting geometry sources

New strokes use `renderer: "hobby-v1"`: `hobby.mjs` fits a cubic centerline,
`ink-geometry.mjs` samples it with interpolated pressure and feeds the **outline
stage only** of perfect-freehand 1.2.3. No additional centerline smoothing is
applied. The fitted centerline also drives whole-stroke eraser hit testing.

## Hobby implementation

Knotera implements Hobby's spline construction in [hobby.mjs](hobby.mjs).
The angle equations, Thomas tridiagonal solver, endpoint curl and velocity
function are retained. The algorithm is J. D. Hobby, “Smooth, easy to compute
interpolating splines”, Discrete & Computational Geometry 1 (1986), 123–140.
The control points are checked against a METAFONT/Python reference fixture in
[ink-geometry-check.mjs](../../tools/knotera/ink-geometry-check.mjs).

Adaptations: collapse consecutive coincident knots, reject invalid tuning,
fall back to straight controls for nonfinite solver results, bound oversized
handles when sampling, adaptively subdivide cubics, and interpolate pressure
without changing source samples. No GoodNotes binaries, shaders, models or
textures are included. GoodNotes' actual default handwriting fitter remains
unverified; this implementation is not represented as an exact reconstruction.

## Pressure outlines and legacy strokes

perfect-freehand 1.2.3 is vendored under MIT; see
[`../../vendor/perfect-freehand/LICENSE`](../../vendor/perfect-freehand/LICENSE)
and its README for provenance. It remains responsible for pressure-dependent
width, joins and caps. Highlighter uses constant width and one SVG path per
stroke so a self-crossing does not compound opacity within that stroke.

Untagged strokes retain the original `getStroke` pipeline and options.
They are never silently converted. `hobby-v1` uses the same completed geometry
for preview, commit and replay, in a fixed 1000-unit-wide page space. CSS size
and DPR do not select the geometry. Submitted samples remain normalized page
coordinates; no filtered, interpolated or predicted point is persisted.

The optional renderer field is validated by the API and omitted for legacy
strokes, including operation checksums, to preserve pre-upgrade retries. Ship
the API and frontend together: an older server rejects the new renderer tag.
Any future visual algorithm change needs a new renderer version.
