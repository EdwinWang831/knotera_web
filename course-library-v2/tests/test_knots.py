"""结: knots tie the materials of a subject together; isolated data, no model calls."""
import json
import os
import tempfile

os.environ.setdefault('CLASSROOM_DATA_DIR', tempfile.mkdtemp(prefix='knots-tests-'))
os.environ.setdefault('DISCOVER_WEB_SEARCH', '0')
os.environ.setdefault('CLASSROOM_ASR_URL', 'http://127.0.0.1:1')
os.environ.setdefault('CLASSROOM_LLM_URL', 'http://127.0.0.1:1')
os.environ.setdefault('CLASSROOM_TAILSCALE_LOGIN', '')
os.environ.setdefault('CLASSROOM_ALLOWED_HOSTS', '')
import fitz
import pytest
from fastapi.testclient import TestClient
from classroom import api
from classroom.knots import key, parse_suggestions, wikilinks


def pdf(*pages):
    doc = fitz.open()
    for text in pages:
        doc.new_page().insert_text((50, 60), text)
    body = doc.tobytes(); doc.close()
    return body


@pytest.fixture
def lib():
    with api.store.connect() as c:
        for table in ('knot_ties', 'knot_names', 'knots', 'knot_marks', 'knot_links', 'knot_parsed', 'reader_state', 'knot_text_stale',
                      'signals', 'library_metadata', 'library_inbox', 'library_materials', 'library_subjects'):
            c.execute('DELETE FROM ' + table)
    with TestClient(api.app) as c:
        sid = c.post('/api/library/subjects', json={'name': '数学分析'}).json()['id']

        def add(name, category, *pages, points=()):
            m = c.post(f'/api/library/subjects/{sid}/documents', data={'category': category},
                       files={'file': (name + '.pdf', pdf(*pages), 'application/pdf')}).json()
            with api.store.connect() as db:
                db.execute('INSERT OR REPLACE INTO library_metadata VALUES(?,?,?)',
                           (m['id'], '', json.dumps({'result': {'knowledge_points': list(points)}}, ensure_ascii=False)))
            return m
        book = add('教材', 'textbook', 'Uniform continuity on an interval.', 'Cantor theorem: continuous on [a,b].',
                   points=[{'text': '一致连续的定义', 'page': 1, 'quote': 'Uniform continuity'},
                           {'text': 'Cantor 定理与一致连续', 'page': 2, 'quote': 'Cantor theorem'}])
        slides = add('课件', 'slides', 'Lecture 5: uniform continuity.', 'Examples.', 'More on uniform continuity.',
                     points=[{'text': '一致连续与连续的区别', 'page': 1, 'quote': 'uniform continuity'}])
        drill = add('习题', 'exercise', 'Exercise 1: prove f is uniformly continuous.',
                    points=[{'text': '证明函数一致连续', 'page': 1, 'quote': 'prove f'}])
        yield c, sid, {'book': book, 'slides': slides, 'drill': drill}


def knots_of(c, sid):
    r = c.get(f'/api/library/subjects/{sid}/knots'); assert r.status_code == 200, r.text
    return r.json()


def by_name(view, name):
    return next(k for k in view['knots'] if k['name'] == name)


def mark(c, material, *annotations, variant=''):
    r = c.patch(f'/api/documents/{material["document_id"]}/reader-state' + (f'?variant={variant}' if variant else ''),
                json={'ops': [{'op': 'put', 'annotation': a} for a in annotations]})
    assert r.status_code == 200, r.text


def test_names_and_links_fold_case_width_and_spaces():
    assert key('Cantor 定理') == key('cantor定理') == key('ｃａｎｔｏｒ　定理')
    assert wikilinks('见 [[一致连续]]、[[Cantor 定理|这条定理]] 和 [[极限#定义]]；答案引用 [[3]] 不算') == \
        {key('一致连续'): '一致连续', key('Cantor 定理'): 'Cantor 定理', key('极限'): '极限'}


def test_a_knot_gathers_threads_from_every_kind_of_material(lib):
    c, sid, m = lib
    assert knots_of(c, sid)['untied_points'] == 4
    r = c.post(f'/api/library/subjects/{sid}/knots', json={'name': '一致连续'}); assert r.status_code == 201, r.text
    knot = r.json()['knot']
    assert knot['kinds'] == {'textbook': 2, 'slides': 1, 'exercise': 1} and knot['materials'] == 3
    assert knot['tightness'] == 'tight' and knot['hints'] == []
    # The same name again opens the knot that has it, as 新建科目 does.
    again = c.post(f'/api/library/subjects/{sid}/knots', json={'name': ' 一致 连续 '}).json()
    assert again['existing'] and again['knot']['id'] == knot['id']
    c.post(f'/api/library/subjects/{sid}/knots', json={'name': 'cantor定理'})
    view = knots_of(c, sid)
    assert view['untied_points'] == 0 and len(view['knots']) == 2
    cantor = by_name(view, 'cantor定理')
    assert cantor['tightness'] == 'loose' and [h['kind'] for h in cantor['hints']] == ['unpracticed', 'single']
    # Knots tied on the same page are related.
    assert view['edges'] == [{'a': min(knot['id'], cantor['id']), 'b': max(knot['id'], cantor['id']), 'weight': 1}]
    detail = c.get('/api/knots/' + knot['id']).json()
    assert [(t['category'], t['page'], t['origin']) for t in detail['threads']] == \
        [('textbook', 1, 'point'), ('textbook', 2, 'point'), ('slides', 1, 'point'), ('exercise', 1, 'point')]
    assert detail['related'] == [{'id': cantor['id'], 'weight': 1, 'name': 'cantor定理'}]


def test_written_links_ghosts_and_questions(lib):
    c, sid, m = lib
    knot = c.post(f'/api/library/subjects/{sid}/knots', json={'name': '一致连续'}).json()['knot']
    mark(c, m['slides'], {'id': 'k1', 'page': 3, 'color': 'blue', 'quote': 'More on uniform continuity.',
                          'comment': '和 [[一致连续]] 有关，也用到 [[Heine 定理]]；见答案 [[2]]'},
         {'id': 'k2', 'page': 2, 'color': 'yellow', 'comment': '普通批注'})
    mark(c, m['book'], {'id': 'q1', 'page': 1, 'color': 'pink', 'comment': '为什么要求对所有点同一个 δ？'})
    view = knots_of(c, sid)
    k = by_name(view, '一致连续')
    assert k['threads'] == 5 and k['open'] == 1 and k['tightness'] == 'tied'
    assert {'kind': 'open', 'text': '1 个疑问还没弄懂'} in k['hints']
    assert [(g['name'], g['count']) for g in view['ghosts']] == [('Heine 定理', 1)]
    detail = c.get('/api/knots/' + knot['id']).json()
    written = [t for t in detail['threads'] if t['origin'] == 'mark']
    assert [(t['page'], t['shown'], t['mark_id'], t['color']) for t in written] == [(3, 3, 'k1', 'blue')]
    assert [(q['title'], q['page'], q['comment']) for q in detail['marks']] == [('教材', 1, '为什么要求对所有点同一个 δ？')]
    # A state not changed since it was read is not parsed again; a change is.
    parsed = api.store.rows('SELECT * FROM knot_parsed ORDER BY state_key')
    knots_of(c, sid)
    assert api.store.rows('SELECT * FROM knot_parsed ORDER BY state_key') == parsed
    mark(c, m['book'], {'id': 'q1', 'page': 1, 'color': 'green', 'resolved': 1, 'comment': '为什么要求对所有点同一个 δ？'})
    k = by_name(knots_of(c, sid), '一致连续')
    assert (k['open'], k['understood'], k['tightness']) == (0, 1, 'tight')
    # Tying the ghost's name makes it a knot, and the written link arrives there.
    heine = c.post(f'/api/library/subjects/{sid}/knots', json={'name': 'heine定理'}).json()['knot']
    view = knots_of(c, sid)
    assert view['ghosts'] == [] and by_name(view, 'heine定理')['threads'] == 1
    # Untying a knot leaves what was written, which is a ghost again.
    assert c.delete('/api/knots/' + heine['id']).status_code == 200
    assert [g['name'] for g in knots_of(c, sid)['ghosts']] == ['Heine 定理']


def test_rename_keeps_old_names_and_merge_moves_them(lib):
    c, sid, m = lib
    one = c.post(f'/api/library/subjects/{sid}/knots', json={'name': '一致连续'}).json()['knot']
    mark(c, m['slides'], {'id': 'k1', 'page': 2, 'color': 'blue', 'comment': '[[一致连续]]'})
    renamed = c.patch('/api/knots/' + one['id'], json={'name': '一致连续性'}).json()['knot']
    assert renamed['name'] == '一致连续性' and renamed['aliases'] == ['一致连续']
    assert renamed['threads'] == 5   # the written [[一致连续]] still arrives through the old name
    cantor = c.post(f'/api/library/subjects/{sid}/knots', json={'name': 'Cantor 定理', 'aliases': ['康托尔定理']}).json()['knot']
    r = c.patch('/api/knots/' + cantor['id'], json={'aliases': ['一致连续']})
    assert r.status_code == 409 and '一致连续性' in r.json()['detail']
    tie = c.post('/api/knots/' + cantor['id'] + '/ties', json={'material_id': m['slides']['id'], 'page': 3}).json()
    assert any(t['origin'] == 'hand' and t['page'] == 3 for t in tie['threads'])
    merged = c.post('/api/knots/' + cantor['id'] + '/merge', json={'into': one['id']}).json()
    assert sorted(merged['knot']['aliases']) == ['Cantor 定理', '一致连续', '康托尔定理']
    assert any(t['origin'] == 'hand' and t['page'] == 3 for t in merged['threads'])
    assert c.get('/api/knots/' + cantor['id']).status_code == 404
    other = c.post('/api/library/subjects', json={'name': '线性代数'}).json()['id']
    stranger = c.post(f'/api/library/subjects/{other}/knots', json={'name': '线性映射'}).json()['knot']
    assert c.post('/api/knots/' + stranger['id'] + '/merge', json={'into': one['id']}).status_code == 422


def test_loose_threads_can_be_tied_and_automatic_ones_cut(lib):
    c, sid, m = lib
    knot = c.post(f'/api/library/subjects/{sid}/knots', json={'name': 'uniform continuity'}).json()
    assert knot['knot']['threads'] == 2   # the two points quoting it
    loose = knot['mentions']
    assert [(x['title'], x['page']) for x in loose['items']] == [('课件', 3)] and loose['total'] == 1
    assert loose['items'][0]['match'] == 'uniform continuity'
    tied = c.post(f'/api/knots/{knot["knot"]["id"]}/ties',
                  json={'material_id': m['slides']['id'], 'page': 3, 'quote': 'uniform continuity'}).json()
    assert tied['mentions']['total'] == 0 and tied['knot']['threads'] == 3
    hand = next(t for t in tied['threads'] if t['origin'] == 'hand')
    cut = c.post(f'/api/knots/{knot["knot"]["id"]}/ties', json={'material_id': m['book']['id'], 'page': 1, 'state': 'cut'}).json()
    assert [(t['title'], t['page']) for t in cut['threads']] == [('课件', 1), ('课件', 3)]
    assert cut['mentions']['total'] == 0   # a cut page is not offered again
    back = c.delete(f'/api/knots/{knot["knot"]["id"]}/ties/{hand["tie_id"]}').json()
    assert [(x['title'], x['page']) for x in back['mentions']['items']] == [('课件', 3)]
    other = c.post('/api/library/subjects', json={'name': '线性代数'}).json()['id']
    foreign = c.post(f'/api/library/subjects/{other}/documents', files={'file': ('x.pdf', pdf('Other'), 'application/pdf')}).json()
    assert c.post(f'/api/knots/{knot["knot"]["id"]}/ties', json={'material_id': foreign['id'], 'page': 1}).status_code == 404
    assert c.post(f'/api/knots/{knot["knot"]["id"]}/ties', json={'material_id': m['drill']['id'], 'page': 9}).status_code == 422
    # A trashed material's threads leave with it, and come back with it.
    c.post(f'/api/library/materials/{m["slides"]["id"]}/trash')
    assert c.get('/api/knots/' + knot['knot']['id']).json()['knot']['threads'] == 0
    c.post(f'/api/library/materials/{m["slides"]["id"]}/restore')
    assert c.get('/api/knots/' + knot['knot']['id']).json()['knot']['threads'] == 1


def test_marks_in_the_clear_edition_are_placed_on_source_pages(lib, monkeypatch):
    c, sid, m = lib
    from classroom.memory import RETYPESET_MAPS
    monkeypatch.setitem(RETYPESET_MAPS, m['book']['document_id'], [(1, 1), (5, 2)])
    knot = c.post(f'/api/library/subjects/{sid}/knots', json={'name': '一致连续'}).json()['knot']
    mark(c, m['book'], {'id': 'r1', 'page': 5, 'color': 'pink', 'comment': '[[一致连续]] 为什么？'}, variant='retypeset')
    detail = c.get('/api/knots/' + knot['id']).json()
    written = next(t for t in detail['threads'] if t['origin'] == 'mark')
    assert (written['page'], written['shown'], written['edition']) == (2, 5, 'retypeset')
    assert detail['knot']['open'] == 1


def test_suggestions_must_name_what_they_tie(lib, monkeypatch):
    c, sid, m = lib
    existing = c.post(f'/api/library/subjects/{sid}/knots', json={'name': 'Cantor 定理'}).json()['knot']
    seen = {}

    async def analyze(system, context):
        seen['context'] = context
        ids = {p['text']: p['id'] for p in context['points']}
        return json.dumps({'knots': [
            {'name': '一致连续', 'aliases': ['一致连续性', '连续的区别', '函数一致连续'], 'points': [ids['一致连续的定义'], ids['证明函数一致连续'], 'p99'], 'reason': '定义与习题'},
            {'name': '等度连续', 'points': [ids['一致连续的定义'], ids['证明函数一致连续']], 'reason': '编造的结名'},
            {'name': '连续的区别', 'points': [ids['一致连续与连续的区别']], 'reason': '只有一个成员'},
            {'name': 'cantor定理', 'points': [ids['一致连续的定义']], 'reason': '已有的结补成员'},
        ]}, ensure_ascii=False)
    monkeypatch.setattr(api.pipeline.spark, 'analyze', analyze)
    r = c.post(f'/api/library/subjects/{sid}/knots/suggest'); assert r.status_code == 200, r.text
    got = r.json()['suggestions']
    assert seen['context']['existing'] == ['Cantor 定理']
    # Points no knot holds come first: the Cantor point is already on a knot.
    assert seen['context']['points'][-1]['text'] == 'Cantor 定理与一致连续'
    assert [(s['name'], s['knot_id']) for s in got] == [('一致连续', None), ('Cantor 定理', existing['id'])]
    assert got[0]['aliases'] == ['函数一致连续']   # only names written in its own members and [p['title'] for p in got[0]['points']] == ['教材', '习题']
    assert all(p['by_name'] for p in got[0]['points']) and got[1]['points'][0]['by_name'] is False

    async def broken(system, context):
        return '不是 JSON'
    monkeypatch.setattr(api.pipeline.spark, 'analyze', broken)
    r = c.post(f'/api/library/subjects/{sid}/knots/suggest')
    assert r.status_code == 502 and '再试一次' in r.json()['detail']


def test_parse_suggestions_rejects_invented_names():
    points = {'p0': {'text': '二元函数极限的定义', 'quote': 'lim f(x,y)'}, 'p1': {'text': '累次极限与二重极限', 'quote': ''}}
    raw = json.dumps({'knots': [{'name': '二重极限', 'points': ['p0', 'p1']}, {'name': '极限', 'points': [0, 1]}, {'name': '洛必达法则', 'points': ['p0', 'p1']}]})
    assert [s['name'] for s in parse_suggestions(raw, points, {})] == ['二重极限', '极限']
    with pytest.raises(ValueError):
        parse_suggestions('{"items": []}', points, {})


def set_pages(material, *texts):
    # As OCR, proofreading or capture rewrite a document's pages.
    pages = [{'page': i + 1, 'text': t, 'usable': True} for i, t in enumerate(texts)]
    api.store.execute('UPDATE documents SET pages=? WHERE id=?', (json.dumps(pages, ensure_ascii=False), material['document_id']))


def loose(c, knot_id):
    return [(x['title'], x['page']) for x in c.get('/api/knots/' + knot_id).json()['mentions']['items']]


def test_the_index_finds_the_same_loose_threads_as_reading_every_page(lib, monkeypatch):
    c, sid, m = lib
    assert api.knots_runtime['fts']['on']
    set_pages(m['slides'], 'Lecture 5: uniform continuity.', '极限 与连续', 'More on uniform continuity and 极\n限.')
    set_pages(m['drill'], 'Exercise: ＵＮＩＦＯＲＭ\nContinuity of f.', 'Note x"yz here.')
    ids = {name: c.post(f'/api/library/subjects/{sid}/knots', json={'name': name}).json()['knot']['id']
           for name in ('uniform continuity', '极限', 'x"yz')}
    c.post(f'/api/knots/{ids["极限"]}/ties', json={'material_id': m['slides']['id'], 'page': 2, 'state': 'cut'})
    indexed = {name: c.get('/api/knots/' + i).json()['mentions'] for name, i in ids.items()}
    assert [(x['title'], x['page']) for x in indexed['uniform continuity']['items']] == [('课件', 3), ('习题', 1)]
    assert indexed['uniform continuity']['items'][1]['match'] == 'ＵＮＩＦＯＲＭ Continuity'   # width, case and a line break
    assert [(x['title'], x['page']) for x in indexed['极限']['items']] == [('课件', 3)]   # two characters; page 2 was cut
    assert [(x['title'], x['page']) for x in indexed['x"yz']['items']] == [('习题', 2)]
    monkeypatch.setitem(api.knots_runtime['fts'], 'on', False)
    assert {name: c.get('/api/knots/' + i).json()['mentions'] for name, i in ids.items()} == indexed


def test_the_index_follows_page_text_however_it_changes(lib):
    c, sid, m = lib
    knot = c.post(f'/api/library/subjects/{sid}/knots', json={'name': 'uniform continuity'}).json()['knot']['id']
    assert loose(c, knot) == [('课件', 3)]
    set_pages(m['drill'], 'Now about uniform continuity.')
    assert loose(c, knot) == [('课件', 3), ('习题', 1)]
    set_pages(m['slides'], 'Lecture 5: uniform continuity.', 'Examples.', 'Nothing here.')
    assert loose(c, knot) == [('习题', 1)]
    assert api.store.rows('SELECT * FROM knot_text_stale') == []
    # A document deleted for good leaves the index the next time it is searched.
    doc = m['drill']['document_id']
    assert c.delete(f'/api/library/materials/{m["drill"]["id"]}').json()['document_deleted']
    assert loose(c, knot) == []
    assert api.store.rows('SELECT rowid FROM knot_text WHERE document_id=?', (doc,)) == []
    assert api.store.rows('SELECT * FROM knot_text_stale') == []


def test_documents_from_before_the_index_are_read_in(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from classroom import knots
    from classroom.store import Store
    store = Store(tmp_path)
    store.execute('INSERT INTO documents VALUES(?,?,?,?)', ('old', 'old.pdf', '', '[]'))
    real = knots.trigram
    # A SQLite without the trigram tokenizer reads every page instead, and documents stay writable.
    monkeypatch.setattr(knots, 'trigram', lambda c: False)
    assert knots.install(FastAPI(), store, None, str)['fts'] == {'on': False}
    assert store.one("SELECT name FROM sqlite_master WHERE name='knot_text'") is None
    store.execute("UPDATE documents SET pages='[]' WHERE id='old'")
    monkeypatch.setattr(knots, 'trigram', real)
    assert knots.install(FastAPI(), store, None, str)['fts'] == {'on': True}
    assert store.rows('SELECT document_id FROM knot_text_stale') == [{'document_id': 'old'}]


def signal(ann_id):
    return api.store.one("SELECT knot_id, concept FROM signals WHERE src LIKE ? AND valid_until IS NULL", (f'ann:{ann_id}:%',))


def test_signals_are_anchored_to_knots_and_follow_them(lib):
    c, sid, m = lib
    # Before any knot, a question is anchored as it always was (here to its own words: no organize job ran).
    mark(c, m['book'], {'id': 'q1', 'page': 1, 'color': 'pink', 'comment': '为什么要求对所有点同一个 δ？'})
    assert dict(signal('q1')) == {'knot_id': None, 'concept': '为什么要求对所有点同一个 δ？'}
    # Tying a knot anchors the question that was already there.
    knot = c.post(f'/api/library/subjects/{sid}/knots', json={'name': '一致连续'}).json()['knot']
    assert dict(signal('q1')) == {'knot_id': knot['id'], 'concept': '一致连续'}
    # A new question on a page the knot runs through is anchored as it is written.
    mark(c, m['slides'], {'id': 'q2', 'page': 1, 'color': 'pink', 'comment': '这里的 δ 和上一页的一样吗？'})
    assert signal('q2')['knot_id'] == knot['id']
    # Two knots on one page: the text naming one decides, otherwise no anchor rather than a guess.
    cantor = c.post(f'/api/library/subjects/{sid}/knots', json={'name': 'Cantor 定理'}).json()['knot']
    mark(c, m['book'], {'id': 'q3', 'page': 2, 'color': 'pink', 'comment': 'Cantor 定理为什么要闭区间？'},
         {'id': 'q4', 'page': 2, 'color': 'pink', 'comment': '这一步没看懂'})
    assert signal('q3')['knot_id'] == cantor['id']
    assert dict(signal('q4')) == {'knot_id': None, 'concept': '这一步没看懂'}
    # A page no knot runs through takes the one knot a knowledge point within two pages is on.
    mark(c, m['slides'], {'id': 'q5', 'page': 2, 'color': 'pink', 'comment': '例子里的函数为什么不行？'})
    assert signal('q5')['knot_id'] == knot['id']
    # Which rule decided is told, for showing why a signal is where it is.
    rule = lambda doc, page, text: (api.knots_runtime['anchor'](sid, doc, page, text) or {}).get('by')
    assert rule(m['book']['document_id'], 2, 'Cantor 定理') == 'name' and rule(m['slides']['document_id'], 1, '') == 'page'
    assert rule(m['slides']['document_id'], 2, '') == 'near' and rule(m['book']['document_id'], 2, '') is None
    # Renaming the knot renames the concept; merging moves the signals; untying leaves the quotation.
    c.patch('/api/knots/' + knot['id'], json={'name': '一致连续性'})
    assert dict(signal('q2')) == {'knot_id': knot['id'], 'concept': '一致连续性'}
    c.post('/api/knots/' + cantor['id'] + '/merge', json={'into': knot['id']})
    assert signal('q3')['knot_id'] == knot['id'] and signal('q4')['knot_id'] == knot['id']
    assert c.delete('/api/knots/' + knot['id']).status_code == 200
    assert dict(signal('q2')) == {'knot_id': None, 'concept': '这里的 δ 和上一页的一样吗？'}
    # Retired signals are history: the knot they had stays on them.
    knot = c.post(f'/api/library/subjects/{sid}/knots', json={'name': '一致连续'}).json()['knot']
    mark(c, m['slides'], {'id': 'q2', 'page': 1, 'color': 'green', 'resolved': 1, 'comment': '这里的 δ 和上一页的一样吗？'})
    retired = api.store.one("SELECT knot_id FROM signals WHERE src='ann:q2:question'")
    assert retired['knot_id'] == knot['id'] and signal('q2')['knot_id'] == knot['id']
    questions = c.get('/api/memory/profile').json()['subjects']
    assert {q['knot_id'] for s in questions if s['id'] == sid for q in s['questions']} == {knot['id']}


def test_a_knot_loosens_with_time_and_tightens_again(lib, monkeypatch):
    from classroom import knots
    c, sid, m = lib
    knot = c.post(f'/api/library/subjects/{sid}/knots', json={'name': '一致连续'}).json()['knot']
    # Taught, practised, in three materials, nothing open: the materials tie it tight, but the reader never touched it.
    t = knot['tension']
    assert knot['tightness'] == 'tight' and t['made'] == 'tight' and t['structure'] == 1.0
    assert (t['hold'], t['score'], t['touches']) == (None, 0, [])
    day = knots.DAY
    start = (knots.now() // day) * day + day / 2
    clock = {'t': start}
    monkeypatch.setattr(knots, 'now', lambda: clock['t'])
    def touch(ann_id):
        with api.store.connect() as db:
            db.execute("UPDATE signals SET created=? WHERE src LIKE ?", (clock['t'], f'ann:{ann_id}:%'))
    mark(c, m['book'], {'id': 'u1', 'page': 1, 'color': 'green', 'resolved': 1, 'comment': '一致连续：同一个 δ 管住所有点'}); touch('u1')
    k = by_name(knots_of(c, sid), '一致连续')
    assert k['tension']['hold'] == 1.0 and k['tension']['half_life'] == 3.0 and k['tightness'] == 'tight'
    # Four days on, the hold is below half: one step looser, with a hint; a week on, loose.
    clock['t'] = start + 4 * day
    k = by_name(knots_of(c, sid), '一致连续')
    assert k['tightness'] == 'tied' and {'kind': 'slack', 'text': '4 天没碰，开始松了'} in k['hints']
    assert 0.3 < k['tension']['hold'] < 0.5 and k['tension']['made'] == 'tight'
    clock['t'] = start + 7 * day
    assert by_name(knots_of(c, sid), '一致连续')['tightness'] == 'loose'
    # Touched again on another day: tight, and the hold now lasts twice as long.
    mark(c, m['slides'], {'id': 'u2', 'page': 1, 'color': 'blue', 'comment': '和 [[一致连续]] 对照'}); touch('u2')
    k = by_name(knots_of(c, sid), '一致连续')
    assert k['tightness'] == 'tight' and k['tension']['half_life'] == 6.0 and len(k['tension']['touches']) == 2
    clock['t'] = start + 11 * day
    assert by_name(knots_of(c, sid), '一致连续')['tightness'] == 'tight'   # four days with a six-day half-life
    # Day by day, for drawing: zero before the first touch, one on each day touched, falling in between.
    curve = c.get(f'/api/library/subjects/{sid}/knots/tension?days=12').json()
    score = next(x for x in curve['knots'] if x['id'] == knot['id'])['score']
    assert len(curve['times']) == 13 and score[0] == 0 and max(score) == 1.0
    first = score.index(1.0)
    assert score[first + 1] < 1.0 and score[first + 7] == 1.0 and score[-1] < 1.0


def test_signals_from_before_knots_are_anchored_once(lib):
    c, sid, m = lib
    knot = c.post(f'/api/library/subjects/{sid}/knots', json={'name': '一致连续'}).json()['knot']
    mark(c, m['book'], {'id': 'old', 'page': 1, 'color': 'pink', 'comment': '为什么同一个 δ？'})
    mark(c, m['book'], {'id': 'old', 'page': 1, 'color': 'green', 'resolved': 1, 'comment': '为什么同一个 δ？'})
    # As an older library has them: no knot on any signal, live or retired.
    api.store.execute('UPDATE signals SET knot_id=NULL WHERE subject_id=?', (sid,))
    retired = api.store.one("SELECT concept FROM signals WHERE src='ann:old:question'")
    assert api.knots_runtime['reanchor'](sid, backfill=True) == 2
    rows = {r['src']: r for r in api.store.rows("SELECT src, knot_id, concept FROM signals WHERE src LIKE 'ann:old:%'")}
    assert rows['ann:old:question']['knot_id'] == knot['id'] and rows['ann:old:question']['concept'] == retired['concept']
    assert rows['ann:old:understood']['knot_id'] == knot['id'] and rows['ann:old:understood']['concept'] == '一致连续'
    assert api.knots_runtime['reanchor'](sid, backfill=True) == 0
