"""Prepare the data directory of the judges' demo (classroom/demo.py): the sample chapter, and 小林.

    python tools/demo_seed.py --data /srv/knotera-demo/data [--replace]

The sample is the five pages the reader's own demo shows (assets/knotera/book/p-*.png), made into a PDF with an
invisible text layer laid over them line by line (demo/book-text.json): 框选, 选字 and the answers' quotations read
the same text the page shows, formulas as LaTeX. It is filed as 数学分析下册 · 第一章 with its knowledge points. 小林's
earlier ask (demo/xiaolin.json) is recorded as one every visitor sees, every quotation there is checked against the
text layer, and what the demo needs is written to demo.json.

Run it with the demo worker stopped, on an empty directory, or with --replace to start over (every visitor's reading
and asks are deleted). It makes no model calls and needs no keys.
"""
import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
TITLE = '第一章 数项级数（样章）'
POINTS = [(1, '上极限与下极限：尾部上、下确界的极限', '记这个数列的上确界为'),
          (1, '定理 1：用 $\\varepsilon$ 邻域刻画上极限', '对于 $H$ 的任何 $\\varepsilon$ 邻域'),
          (2, '定理 2、3：下极限的刻画；上、下极限是收敛子列极限的最大、最小值', '中所有收敛子列的极限中的最大值'),
          (3, '推论：上、下极限相等时极限存在；例 1、例 2', '的充要条件为'),
          (4, '级数、部分和与收敛的定义', '次部分和（简称部分和）'),
          (5, '例 1 几何级数，例 2 发散级数；命题 1', '部分和数列发散')]


def sample_pdf(fitz):
    """The page images with the transcribed lines over them, invisible: each in a band 60% of its line's height, so a
    box drawn over one line does not catch its neighbours, stretched to the line's width."""
    text = json.loads((APP / 'demo' / 'book-text.json').read_text(encoding='utf-8'))
    width, height = text['size']
    scale, font = 595.28 / width, fitz.Font('cjk')
    pdf = fitz.open()
    for page in text['pages']:
        sheet = pdf.new_page(width=width * scale, height=height * scale)
        sheet.insert_image(sheet.rect, filename=str(APP / text['images'].replace('{n}', str(page['page']))))
        sheet.insert_font(fontname='book', fontbuffer=font.buffer)
        for y0, y1, x0, x1, line in page['lines']:
            size = 0.5 * min(y1 - y0, 46) * scale
            base = fitz.Point(x0 * scale, (y0 + y1) / 2 * scale + 0.4 * size)
            stretch = (x1 - x0) * scale / font.text_length(line, fontsize=size)
            sheet.insert_text(base, line, fontname='book', fontsize=size, render_mode=3, morph=(base, fitz.Matrix(stretch, 1)))
    pdf.subset_fonts()
    pdf.set_metadata({'title': '数学分析下册 · ' + TITLE, 'creator': 'knotera tools/demo_seed.py'})
    return pdf.tobytes(garbage=3, deflate=True)


def seed(api, pdf):
    """Into the classroom app's data directory: the sample filed with its knowledge points, 小林's earlier asks
    recorded, and demo.json for classroom/demo.py. Returns what demo.json holds."""
    import fitz
    from classroom import layout
    from classroom.book_qa import BookHarness, normalized
    from classroom.demo import PRESET, bbox
    store, data = api.store, api.DATA
    persona = json.loads((APP / 'demo' / 'xiaolin.json').read_text(encoding='utf-8'))

    document = api.register_bytes(pdf, '数学分析下册-第一章-样章.pdf')
    subject = {'id': os.urandom(16).hex(), 'name': persona['subject'], 'created': time.time()}
    store.execute('INSERT INTO library_subjects VALUES(?,?,?)', tuple(subject.values()))
    material = api.file_into_subject(subject['id'], document, TITLE, 'textbook')
    blocks = BookHarness(store)._index(store.document(document['id']), 'original')['blocks']

    def cite(page, quote, n):
        """A quotation as the classroom app records a checked one: the passage it is in, and where."""
        block = next((b for b in blocks if b['page'] == page and normalized(quote) in normalized(b['text'])), None)
        if block is None:
            raise SystemExit(f'第 {page} 页找不到引文：{quote}')
        return {'source_id': block['id'], 'page': page, 'variant': 'original', 'rect': block['rect'], 'quote': quote,
                'verified': True, 'extraction': block['extraction'], 'n': [n]}

    def cites(items):
        return [cite(c['page'], c['quote'], n) for n, c in enumerate(items, 1)]

    points = [{'page': page, 'text': text, 'quote': cite(page, quote, 1)['quote']} for page, text, quote in POINTS]
    organization = {'coverage': {'total_pages': document['page_count'], 'text_pages': list(range(1, document['page_count'] + 1)),
                                 'analyzed_pages': list(range(1, document['page_count'] + 1)), 'skipped_pages': [],
                                 'truncated_pages': [], 'ocr_pages': []},
                    'result': {'subject_name': persona['subject'], 'chapter': '第一章 数项级数', 'title': TITLE,
                               'knowledge_points': points, 'related': []}}
    store.execute('INSERT OR REPLACE INTO library_metadata VALUES(?,?,?)',
                  (material['id'], '第一章 数项级数', json.dumps(organization, ensure_ascii=False)))

    # 小林's earlier asks: recorded as the classroom app records an answer, owned by every visitor
    marks = {m['id']: m for m in persona['marks']}
    threads = []
    for thread in persona['threads']:
        mark = marks[thread['mark']]
        x, y, w, h = bbox(mark['rects'])
        rect = {'x': x, 'y': y, 'w': w, 'h': h}
        with fitz.open(store.document(document['id'])['path']) as book:
            sheet = book[mark['page'] - 1]
            selection = sheet.get_text('text', clip=fitz.Rect(x * sheet.rect.width, y * sheet.rect.height,
                                                              (x + w) * sheet.rect.width, (y + h) * sheet.rect.height), sort=True).strip()
        checked = cites(thread['cites'])
        verification = {'status': 'not_requested', 'issues': [], 'revised': False}
        context = {'variant': '', 'page': mark['page'], 'rect': rect, 'parent_ask_id': None,
                   'grounding': {'version': 'demo-seed', 'variant': 'original', 'page': mark['page'], 'rect': rect,
                                 'selected_text': selection, 'warnings': [], 'verification': verification,
                                 'layout': layout.summary(thread['answer'], checked)},
                   'routing': {'mode': 'auto', 'selected': 'local', 'action': 'answer', 'decisions': []},
                   'discussion_state': {'variant': 'original', 'page': mark['page'], 'focus': selection[:1800],
                                        'question': thread['question'], 'verified_source_ids': [c['source_id'] for c in checked],
                                        'unresolved_review_issues': [], 'revision_status': 'not_requested',
                                        'note': '原文定位与未核实复核意见；不能作为已证明的数学结论。'}}
        with store.connect() as c:
            ask = c.execute('INSERT INTO ask_log(ts,doc_id,page,selection,question,answer,cites,is_question,reader_context,parent_id)'
                            ' VALUES(?,?,?,?,?,?,?,0,?,NULL)',
                            (time.time() - thread['ago'], document['id'], mark['page'], selection[:1000], thread['question'],
                             thread['answer'], json.dumps(checked, ensure_ascii=False), json.dumps(context, ensure_ascii=False))).lastrowid
            c.execute('INSERT INTO demo_asks(ask_id,visitor,created) VALUES(?,?,?)', (ask, PRESET, time.time()))
        mark['asks'] = mark.get('asks', []) + [ask]
        threads.append({'mark': thread['mark'], 'asks': [ask], 'ago': thread['ago']})

    config = {'doc_id': document['id'], 'subject_id': subject['id'], 'material_id': material['id'],
              **{k: persona[k] for k in ('student', 'subject', 'title', 'summary', 'beliefs')},
              'marks': persona['marks'], 'threads': threads,
              'suggestions': [{**s, 'cites': cites(s['cites'])} for s in persona['suggestions']]}
    for s in config['suggestions']:
        if not 1 <= s['page'] <= document['page_count']:
            raise SystemExit(f'推荐问题的页码不对：{s["question"]}')
    (data / 'demo.json').write_text(json.dumps(config, ensure_ascii=False, indent=1), encoding='utf-8')
    return config


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--data', required=True, help='the demo worker’s CLASSROOM_DATA_DIR')
    parser.add_argument('--replace', action='store_true', help='delete what is there and start over')
    args = parser.parse_args()
    data = Path(args.data).resolve()
    if data.exists() and any(data.iterdir()):
        if not args.replace:
            raise SystemExit(f'{data} 里已有内容。要重建演示资料（所有访客的阅读和提问都会删除）请加 --replace。')
        if (data / '.worker.lock').exists():
            import fcntl
            with (data / '.worker.lock').open('a') as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise SystemExit('演示服务还在运行，请先停止它。') from None
        shutil.rmtree(data)
    os.environ.update(CLASSROOM_DATA_DIR=str(data), CLASSROOM_LLM_URL='http://127.0.0.1:1', CLASSROOM_ASR_URL='http://127.0.0.1:1',
                      DISCOVER_AUTO='0', DISCOVER_WEB_SEARCH='0')
    sys.path.insert(0, str(APP))
    import fitz
    from classroom import api
    config = seed(api, sample_pdf(fitz))
    print(json.dumps({'data': str(data), 'document': config['doc_id'], 'preset_asks': [t['asks'] for t in config['threads']],
                      'suggestions': len(config['suggestions'])}, ensure_ascii=False))


if __name__ == '__main__':
    main()
