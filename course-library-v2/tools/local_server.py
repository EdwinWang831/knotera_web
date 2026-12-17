"""Isolated server for the knotera browser checks: temporary data, a simulated model, no external calls.

    python tools/local_server.py --data /tmp/knotera-check --port 8797

Seeds one subject 「分析课程」 with two one-page PDFs and writes fixture PDFs to
<data>/fixtures. The simulated model streams 问书 answers slowly and returns a fixed
organising result, so recognition runs without Mathpix, Qwen or LaTeX.

A pretend web site on the next port (<port+1>) serves pages to capture: an article with a
figure (robots.html), a PDF (paper.pdf) and a page with no article in it (empty.html).
Capture may reach this server's own address; no other server allows that.

发现 follows a feed (feed.xml) and a listing page (notes/) on that site instead of its real
sources, never runs on its own here, and the simulated model scores its candidates by title.

问书 draws a picture when a question mentions 一致收敛 or 画 (the simulated decision model says
yes; a simple picture, so the local model draws it), written by a simulated model after a short
wait; asked for 坏图, the first program does not parse and its correction (by Max) does.

A question with 证明 in it is judged hard, so the simulated Max review follows its answer after a
short wait; with 有误 as well, the review raises an issue that a revision can be asked for.

With --knots, a subject 「数学分析」 is seeded for 结: a textbook, slides, a board photo, exercises and notes on
uniform convergence, each with organised knowledge points; two knots (一致收敛, M 判别法), a question on the slides
and a 联系 note naming [[一致收敛]] and the not-yet-tied [[Dini 定理]]. AI 打结 there proposes 逐项求导 and 连续性,
the names shared by points of different materials.

Asked about 条件, the simulated model lays its answer out with every component (steps, conditions checked, a
self-test, next questions) and links a quotation; asked for 坏排版, it writes a quiz without a key and a component
left open, which are shown as written paragraphs or left out.
"""
import argparse
import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--data', required=True)
parser.add_argument('--port', type=int, default=8797)
parser.add_argument('--knots', action='store_true', help='seed a subject for 结')
args = parser.parse_args()
data = Path(args.data).resolve()
if data.exists():
    shutil.rmtree(data)
os.environ.update(CLASSROOM_DATA_DIR=str(data), CLASSROOM_LLM_URL='http://127.0.0.1:1', CLASSROOM_ASR_URL='http://127.0.0.1:1',
                  CLASSROOM_TAILSCALE_LOGIN='', CLASSROOM_ALLOWED_HOSTS='', CAPTURE_ALLOW_PRIVATE='1', DISCOVER_AUTO='0', DISCOVER_WEB_SEARCH='0')
os.environ.pop('MATHPIX_APP_ID', None); os.environ.pop('MATHPIX_APP_KEY', None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fitz
import uvicorn
from fastapi.testclient import TestClient
from classroom import api

ANSWER = '先看定义：极限与路径无关。\n\n第一步，取 $\\epsilon>0$。第二步，放缩到 $x^2+y^2<\\delta^2$。第三步，得出结论。'
REPLY = json.dumps({'answer': ANSWER, 'cites': [{'source_id': 'p1-b1', 'quote': 'Limits and continuity.'}]}, ensure_ascii=False)
LAID_OUT = r"""先看结论：这里不能直接用定理 [[1]]。

::steps
## 写出要比较的量
取 $\epsilon>0$，考察 $\sup |f_n - f|$。
## 放缩
放缩到 $x^2+y^2<\delta^2$。
## 得出结论
上确界不趋于 $0$，所以不一致收敛 [[1]]。
::

::conditions 定理 1（一致收敛保持连续）
- [x] 每个 $f_n$ 连续 —— 多项式
- [ ] 一致收敛 —— 上确界恒为 $1$
- [?] 区间是闭的 —— 题目没说端点
::

::quiz
? $x^n$ 在 $[0,1)$ 上一致收敛吗？
- [ ] 一致收敛
- [x] 不一致收敛
> 上确界恒为 $1$，不趋于 $0$。
::

::next
- 举一个一致收敛的例子
- 为什么要求闭区间
::"""
BROKEN_LAYOUT = '排版坏了的回答。\n\n::quiz\n? 没有正确选项的题\n- [ ] 甲\n- [ ] 乙\n::\n\n::steps\n## 只有一步\n这一步之后没有结束行'
def reply_for(question):
    answer = LAID_OUT if '条件' in question else BROKEN_LAYOUT if '坏排版' in question else ANSWER
    return json.dumps({'answer': answer, 'cites': [{'source_id': 'p1-b1', 'quote': 'Limits and continuity.'}]}, ensure_ascii=False)
ORGANIZE = json.dumps({'subject_id': '', 'subject_name': '分析课程', 'chapter': '极限', 'title': '极限讲义', 'reason': '原文涉及极限与连续',
                       'knowledge_points': [{'text': '极限与连续', 'page': 1, 'quote': 'Limits and continuity.'}], 'related': []}, ensure_ascii=False)


async def stream(system, context):
    reply = reply_for(context.get('question', ''))
    step = 5 if reply == REPLY else 16   # a long laid-out answer streams in a few seconds too
    await asyncio.sleep(0.8)
    for i in range(0, len(reply), step):
        await asyncio.sleep(0.12)
        yield reply[i:i + step]


GOOD_WORDS = ('labor', 'wages', 'exposure')


def knot_suggestions(context):
    # 打结: a name shared by the points of more than one material ties them
    knots = []
    for name in ('逐项求导', '连续性', 'x^n'):
        members = [p for p in context['points'] if name in p['text']]
        if len({p['material'] for p in members}) > 1:
            knots.append({'name': name, 'aliases': [], 'points': [p['id'] for p in members], 'reason': f'模拟打结：{"、".join(p["material"] for p in members)}都讲到{name}。'})
    return json.dumps({'knots': knots}, ensure_ascii=False)


async def analyze(system, context):
    if 'points' in context:
        return knot_suggestions(context)
    if 'candidates' in context:   # 发现: titles about work and wages are worth reading, the rest are not
        return json.dumps({'items': [{'id': c['id'], 'score': 9 if any(w in c['title'].lower() for w in GOOD_WORDS) else 2,
                                      'reason': f'模拟推荐：「{c["title"]}」讲的是机器和工作。'} for c in context['candidates']]})
    return ORGANIZE if 'filename' in context else reply_for(context.get('question', ''))


async def proofread(system, context):
    # One suggested change wherever "La limite" appears, one question wherever "epsilon delta" does.
    text = context['text']
    return json.dumps({'corrections': [{'before': 'La limite', 'after': 'La limite corrigée', 'reason': '模拟校对建议'}] if 'La limite' in text else [],
                       'uncertainties': [{'quote': 'epsilon delta', 'reason': '模拟疑点：请对照原页'}] if 'epsilon delta' in text else []})

api.memory_runtime.spark.analyze_stream = stream
api.memory_runtime.spark.analyze = analyze
api.pipeline.spark.analyze = analyze
api.pipeline.spark.analyze_discovery = analyze
async def translate(system, context):
    await asyncio.sleep(.8)  # Keep a visible cancellation window in browser regression checks.
    return json.dumps({'blocks': [{'id': b['id'], 'translation': '译文：极限与路径无关。'+b['text']} for b in context['blocks']], 'terms': []}, ensure_ascii=False)
api.pipeline.spark.translate = translate
api.pipeline.spark.proofread = proofread

from classroom import routing, visualize
PICTURE = r"""标题：$x^n$ 的一致收敛
说明：拖动 $n$，看曲线何时整条进入 $\varepsilon$ 带。
```js
const n = K.slider('$n$', {min: 1, max: 40, step: 1, value: 4, play: true});
const eps = 0.2;
K.plane({x: [0, 0.9], y: [-0.1, 1], height: 240}, p => {
  p.area(eps, -eps, {color: 'accent', opacity: .16});
  p.fn(x => x ** n.value, {color: 'blue', width: 2.4});
});
K.note(() => `$\\sup_{[0,0.9]} x^n = ${K.fmt(0.9 ** n.value, 3)}$`);
```"""
WANTS_PICTURE = ('一致收敛', '画')
_decide = routing.AskRouter.decide


async def decide(self, context, mode='auto'):
    route = await _decide(self, context, mode)
    route['visualize'] = 0.9 if any(w in context['question'] for w in WANTS_PICTURE) else 0.1
    route['picture_writer'] = 'local'
    if '证明' in context['question']:
        route['difficulty'] = 'hard'
    return route


async def review(self, context, answer, image=None):
    await asyncio.sleep(4)
    if '有误' in context['question']:
        return {'status': 'revise', 'issues': [{'kind': 'assumption', 'detail': '模拟复核：第二步缺少一致收敛的条件。', 'source_ids': []}]}
    return {'status': 'accept', 'issues': []}


async def picture_wanted(self, context):
    return 0.9 if any(w in context['question'] for w in WANTS_PICTURE) else 0.1


async def write_picture(router, system, state, trace):
    await asyncio.sleep(1.5)
    if 'errors' in state:
        return PICTURE.replace('标题：', '标题：改正后的 ')
    return PICTURE.replace('K.plane(', 'K.plane((') if '坏图' in state['question'] else PICTURE

routing.AskRouter.decide = decide
routing.AskRouter.picture_wanted = picture_wanted
routing.AskRouter.review = review
visualize.configured = lambda: True
visualize.model = write_picture
visualize.local_model = write_picture


def pdf(text, pages=1, size=(595, 842), noise=0):
    """A PDF with real text on each page; `noise` adds an incompressible image of that many bytes."""
    document = fitz.open()
    for i in range(pages):
        page = document.new_page(width=size[0], height=size[1])
        page.insert_text((60, 80), f'Limits and continuity. {text} Page {i + 1} of the lecture notes.')
    if noise:
        side = int((noise / 3) ** .5)
        page.insert_image(fitz.Rect(60, 120, 500, 560), pixmap=fitz.Pixmap(fitz.csRGB, side, side, os.urandom(side * side * 3), 0))
    body = document.tobytes()
    document.close()
    return body


fixtures = data / 'fixtures'
fixtures.mkdir(parents=True)
for name in ('第三讲', '第四讲', '黑板照片', '习题课一', '习题课二', '期中复习'):
    (fixtures / f'{name}.pdf').write_bytes(pdf(f'{name} fixture.'))
# files that are not PDF: a Word document and a phone photo (stored sideways, upright by its EXIF), which the server
# turns into PDF; and a zip, which it does not take
def docx(text):
    import io, zipfile
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        z.writestr('[Content_Types].xml', '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr('_rels/.rels', '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr('word/document.xml', '<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                   f'<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>')
    return out.getvalue()
(fixtures / '讲义.docx').write_bytes(docx('Limits and continuity. 讲义：多元函数的极限与连续。'))
(fixtures / '第五讲.docx').write_bytes(docx('Limits and continuity. 第五讲：偏导数与全微分。'))
from PIL import Image
photo = Image.new('RGB', (800, 600), (40, 44, 52)); exif = Image.Exif(); exif[0x0112] = 6
photo.save(fixtures / '黑板照片.jpg', 'JPEG', exif=exif)
(fixtures / 'notes.zip').write_bytes(b'PK\x03\x04 not a document')
document = fitz.open()
for text in ('Limits and continuity. La limite du chemin, page one of the lecture notes.', 'Only epsilon delta here, page two of the lecture notes.',
             'La limite et epsilon delta, page three of the notes.'):
    document.new_page().insert_text((50, 60), text)
(fixtures / '三页讲义.pdf').write_bytes(document.tobytes()); document.close()
# Split runs and superscripts reproduce the selection risks of a typeset equation.
with fitz.open() as selection_pdf:
    sheet = selection_pdf.new_page()
    for row in range(4):
        y = 160 + row * 80
        prefix = f'Row {row + 1}: compute x'
        sheet.insert_text((72, y), prefix, fontsize=12)
        x = 72 + fitz.get_text_length(prefix, fontsize=12)
        sheet.insert_text((x, y - 5), '2', fontsize=7)
        sheet.insert_text((x + 6, y), ' + 1, then continue.', fontsize=12)
    (fixtures / 'selection-runs.pdf').write_bytes(selection_pdf.tobytes())
(fixtures / '横版课件.pdf').write_bytes(pdf('Landscape slides.', pages=3, size=(960, 540)))
# Larger than one 8 MB upload piece, so they go through the resumable upload.
(fixtures / '大文件.pdf').write_bytes(pdf('Large scan.', noise=12 * 1024 * 1024))
(fixtures / '大文件续传.pdf').write_bytes(pdf('Large scan to resume.', noise=12 * 1024 * 1024))
def lecture():
    """A 12-page portrait handout with a table of contents, like a chapter of a textbook."""
    document = fitz.open()
    for n in range(1, 13):
        page = document.new_page()
        page.insert_text((72, 90), f'Limits and continuity. Chapter page {n}.', fontsize=16)
        for line in range(18):
            page.insert_text((72, 130 + line * 32), f'Line {line + 1}: the limit of f(x, y) as (x, y) tends to (0, 0) along every path.', fontsize=11)
    document.set_toc([[1, '一、多元函数的概念', 1], [1, '二、二元函数的极限', 4], [1, '三、连续性', 9]])
    body = document.tobytes()
    document.close()
    return body


with TestClient(api.app, base_url='http://127.0.0.1') as client:
    subject = client.post('/api/library/subjects', json={'name': '分析课程'}).json()['id']
    client.post(f'/api/library/subjects/{subject}/documents', files={'file': ('极限讲义.pdf', lecture(), 'application/pdf')}, data={'category': 'textbook'})
    client.post(f'/api/library/subjects/{subject}/documents', files={'file': ('第二讲.pdf', pdf('Second lecture slides.', pages=3, size=(960, 540)), 'application/pdf')})
    other = client.post('/api/library/subjects', json={'name': '线性代数'}).json()['id']
    client.post(f'/api/library/subjects/{other}/documents', files={'file': ('线性映射.pdf', pdf('Linear maps.', pages=4), 'application/pdf')})

def cjk_pdf(*pages):
    document = fitz.open()
    for text in pages:
        page = document.new_page()
        for i, line in enumerate(text.split('\n')):
            page.insert_text((60, 90 + i * 28), line, fontname='china-s', fontsize=13 if i else 17)
    body = document.tobytes()
    document.close()
    return body


if args.knots:
    MATERIALS = [
        ('数学分析·下册', 'textbook', ['§1 一致收敛\n定义：函数列 fn 在 D 上一致收敛于 f，若 sup|fn - f| → 0。',
                                     '魏尔斯特拉斯 M 判别法\n若 |un(x)| ≤ Mn 且 Σ Mn 收敛，则 Σ un 在 D 上一致收敛。',
                                     '连续性定理\n一致收敛的连续函数列，其极限函数连续。',
                                     '逐项积分与逐项求导\n若 fn 一致收敛于 f，则可以逐项积分；逐项求导要求导函数列一致收敛。'],
         [('一致收敛的定义', 1, '一致收敛于 f'), ('魏尔斯特拉斯 M 判别法', 2, 'M 判别法'), ('一致收敛与极限函数的连续性', 3, '其极限函数连续'),
          ('逐项积分与逐项求导', 4, '逐项积分与逐项求导')]),
        ('第十三章 函数列与函数项级数', 'slides', ['一致收敛\n用上确界刻画：sup|fn - f| → 0', 'M 判别法\n例：Σ sin(nx)/n² 在 R 上一致收敛',
                                              '反例\nx^n 在 [0,1) 上收敛但不一致收敛'],
         [('一致收敛的上确界刻画', 1, '用上确界刻画'), ('M 判别法的应用', 2, 'M 判别法'), ('x^n 不一致收敛的反例', 3, '不一致收敛')]),
        ('黑板：一致收敛保持连续', 'board', ['板书\n一致收敛 ⇒ 极限函数连续，ε/3 论证。'], [('一致收敛保持连续性的 ε/3 证明', 1, 'ε/3 论证')]),
        ('第十三章 习题', 'exercise', ['1. 用 M 判别法证明 Σ sin(nx)/n² 一致收敛。', '2. 讨论 x^n 在 [0,1] 上是否一致收敛。',
                                    '3. 设 Σ un\'(x) 一致收敛，证明可以逐项求导。'],
         [('用 M 判别法证明一致收敛', 1, 'M 判别法'), ('判断函数列是否一致收敛', 2, '是否一致收敛'), ('逐项求导的条件', 3, '逐项求导')]),
        ('我的笔记', 'notes', ['笔记\nDini 定理：紧集上单调收敛的连续函数列，若极限连续则一致收敛。'], []),
    ]
    with TestClient(api.app, base_url='http://127.0.0.1') as client:
        sid = client.post('/api/library/subjects', json={'name': '数学分析'}).json()['id']
        made = {}
        for title, category, pages, points in MATERIALS:
            m = client.post(f'/api/library/subjects/{sid}/documents', data={'category': category},
                            files={'file': (title + '.pdf', cjk_pdf(*pages), 'application/pdf')}).json()
            made[category] = m
            api.store.execute('INSERT OR REPLACE INTO library_metadata VALUES(?,?,?)', (m['id'], '', json.dumps({'coverage': {}, 'result': {
                'knowledge_points': [{'text': t, 'page': n, 'quote': q} for t, n, q in points]}}, ensure_ascii=False)))
        client.post(f'/api/library/subjects/{sid}/knots', json={'name': '一致收敛', 'aliases': ['一致收敛性']})
        client.post(f'/api/library/subjects/{sid}/knots', json={'name': 'M 判别法', 'aliases': ['魏尔斯特拉斯判别法']})
        mark = lambda m, a: client.patch(f'/api/documents/{m["document_id"]}/reader-state', json={'ops': [{'op': 'put', 'annotation': a}]})
        mark(made['slides'], {'id': 'kq1', 'page': 3, 'color': 'pink', 'x': .1, 'y': .1, 'w': .6, 'h': .08, 'quote': '不一致收敛',
                              'comment': '为什么 x^n 在 [0,1) 上不一致收敛，在 [0,a] 上却一致收敛？'})
        mark(made['notes'], {'id': 'kl1', 'page': 1, 'color': 'blue', 'x': .1, 'y': .12, 'w': .7, 'h': .06, 'quote': 'Dini 定理',
                             'comment': '单调 + 紧集也能推出 [[一致收敛]]，见 [[Dini 定理]]'})
# ---- a pretend site to capture from ----
import functools, http.server, threading
site = data / 'site'
site.mkdir()
(site / 'robots.html').write_text('''<!doctype html><html><head><meta charset="utf-8"><title>Robots | Example Review</title>
<meta property="og:title" content="What work can robots do?"><meta property="og:site_name" content="Example Review">
<meta name="author" content="Russell Legate-Yang, Maxim Massenkoff"><meta property="article:published_time" content="2026-09-30">
</head><body><nav>Home · Research · Subscribe</nav><article><h1>What work can robots do?</h1>
<p>Limits and continuity. Robots can already perform many physical tasks, mostly in controlled settings such as factories and
warehouses. We measure how exposed each job is by the kind of environment a robot needs to do its tasks.</p>
<h2>Measuring exposure</h2><p>Tasks fall into four tiers: robots cannot do them, robots need a purpose-built cell, a structured
facility such as a warehouse is enough, or robots can work in an unstructured place such as a city road.</p>
<figure><img src="chart.png" alt="Exposure by tier"><figcaption>Figure 1. Share of working hours by tier.</figcaption></figure>
<h2>Costs</h2><p>Even where robots can do a task they usually cost more than people: cost-competitive for a small share of
tasks today, and decades from a tenth of them if prices keep falling at the old pace.</p>
<p>中文段落：机器人在受控环境中已经能完成大量体力劳动，但成本仍是主要障碍。</p></article>
<footer>Copyright · Privacy · Contact</footer></body></html>''', encoding='utf-8')
chart = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 640, 320), 0)
chart.set_rect(chart.irect, (236, 232, 222)); chart.set_rect(fitz.IRect(60, 120, 160, 300), (217, 119, 87)); chart.set_rect(fitz.IRect(220, 60, 320, 300), (217, 119, 87))
(site / 'chart.png').write_bytes(chart.tobytes('png'))
paper = fitz.open()
for n in (1, 2):
    paper.new_page().insert_text((60, 80), f'Limits and continuity. A captured working paper, page {n}.')
paper.set_metadata({'title': 'Exposure of Work to Robots', 'author': 'Example Authors'})
(site / 'paper.pdf').write_bytes(paper.tobytes()); paper.close()
(site / 'empty.html').write_text('<!doctype html><html><body><div id="app"></div><script>render()</script></body></html>')
# ---- what 发现 follows here: a feed and a listing page on the pretend site ----
import time, uuid
from email.utils import formatdate
def essay(title, text, author='Example Authors'):
    return (f'<!doctype html><html><head><meta charset="utf-8"><meta property="og:title" content="{title}">'
            f'<meta property="og:site_name" content="Example Review"><meta name="author" content="{author}">'
            f'<meta name="description" content="{text[:120]}"></head><body><article><h1>{title}</h1>'
            + ''.join(f'<p>{text} Paragraph {n}: limits and continuity of the argument, with the data behind it.</p>' for n in range(1, 5))
            + '</article></body></html>')
(site / 'essays').mkdir(); (site / 'notes').mkdir(); (site / 'more').mkdir()
ESSAYS = [('automation', 'Automation and the labor market', 'Which occupations lose hours when robots arrive, measured across twenty years of payroll data.', 1),
          ('wages', 'Wages after the robots arrived', 'How pay changed in the towns where factories automated first.', 2),
          ('launch', 'RoboVac 3000 launch', 'Our new robot vacuum is here, with a bigger bin.', 1)]
for slug, title, text, _ in ESSAYS:
    (site / 'essays' / f'{slug}.html').write_text(essay(title, text).replace('</article>', '<a href="/paper.pdf">Supplement PDF</a></article>') if slug=='automation' else essay(title,text), encoding='utf-8')
items = ''.join(f'<item><title>{title}</title><link>http://127.0.0.1:{args.port + 1}/essays/{slug}.html</link><description>{text}</description>'
                f'<pubDate>{formatdate(time.time() - days * 86400)}</pubDate></item>' for slug, title, text, days in ESSAYS)
(site / 'feed.xml').write_text(f'<?xml version="1.0"?><rss version="2.0"><channel><title>Example Review</title>{items}</channel></rss>', encoding='utf-8')
NOTES = [('exposure-maps', 'Exposure maps for every job', 'A map of how exposed each job is to automation.'), ('summer-party', 'Our summer party', 'Photos from the party.')]
for slug, title, text in NOTES:
    (site / 'notes' / f'{slug}.html').write_text(essay(title, text), encoding='utf-8')
(site / 'notes' / 'index.html').write_text('<!doctype html><html><head><meta property="og:site_name" content="Example Notes"></head><body>'
                                           '<nav><a href="/">Home</a><a href="/notes/">Notes</a></nav>'
                                           + ''.join(f'<a href="/notes/{slug}.html"><h3>{title}</h3></a>' for slug, title, _ in NOTES) + '</body></html>', encoding='utf-8')
# a third source to follow from the panel
(site / 'more' / 'feed.xml').write_text('<?xml version="1.0"?><rss version="2.0"><channel><title>More Essays</title></channel></rss>', encoding='utf-8')
api.store.execute('DELETE FROM discover_sources')
for name, path, kind in (('Example Review', 'feed.xml', 'feed'), ('Example Notes', 'notes/', 'page')):
    url = f'http://127.0.0.1:{args.port + 1}/{path}'
    api.store.execute('INSERT INTO discover_sources(id,name,url,kind,feed,added) VALUES(?,?,?,?,?,?)', (uuid.uuid4().hex[:12], name, url, kind, url, time.time()))


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass
server = http.server.ThreadingHTTPServer(('127.0.0.1', args.port + 1), functools.partial(Quiet, directory=str(site)))
threading.Thread(target=server.serve_forever, daemon=True).start()
print(f'http://127.0.0.1:{args.port}/course-library-v2/knotera.html  fixtures: {fixtures}  site to capture: http://127.0.0.1:{args.port + 1}/', flush=True)
uvicorn.run(api.app, host='127.0.0.1', port=args.port, log_level='warning')
