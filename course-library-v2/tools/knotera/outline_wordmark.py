# python tools/knotera/outline_wordmark.py <Newsreader-italic.woff2> knotera 72 -0.012 > out.json
# (needs fonttools, brotli, uharfbuzz) — the wordmark as outlines, so the logo files never depend on the font being installed.
# outline a word in Newsreader italic 500 at a given optical size → JSON {d, width, xheight, ascender}
# units: font size = 100 (so 1 unit = 1% of the em); baseline at y = 0, y grows downward like SVG
import sys, json, io
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
import uharfbuzz as hb
src, text, opsz, track = sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4])   # track: letter-spacing in em
f = TTFont(src); inst = instancer.instantiateVariableFont(f, {'opsz': opsz})
inst.flavor = None; buf = io.BytesIO(); inst.save(buf); blob = hb.Blob(buf.getvalue()); face = hb.Face(blob); font = hb.Font(face); font.scale = (face.upem, face.upem)
upem = inst['head'].unitsPerEm; s = 100 / upem
b = hb.Buffer(); b.add_str(text); b.guess_segment_properties(); hb.shape(font, b, {'kern': True, 'liga': True})
gs = inst.getGlyphSet(); order = inst.getGlyphOrder()
pen = SVGPathPen(gs); x = 0.0
for info, pos in zip(b.glyph_infos, b.glyph_positions):
    name = order[info.codepoint]
    tp = TransformPen(pen, (s, 0, 0, -s, (x + pos.x_offset) * s, -pos.y_offset * s))
    gs[name].draw(tp)
    x += pos.x_advance + track * upem
os2 = inst['OS/2']
print(json.dumps({'d': pen.getCommands(), 'width': round((x - track * upem) * s, 2), 'xheight': round(os2.sxHeight * s, 2), 'ascender': round(inst['hhea'].ascent * s, 2)}))
