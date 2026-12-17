import hashlib
import json

import fitz
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from classroom.ink import install
from classroom.store import Store, dump


@pytest.fixture
def account(tmp_path):
    store = Store(tmp_path)
    store.execute('INSERT INTO documents VALUES(?,?,?,?)', ('document1', '课件', 'documents/document1.pdf', dump([{}, {}])))
    app = FastAPI()
    install(app, store)
    return TestClient(app), store


def stroke(id='stroke0001'):
    return {'id': id, 'tool': 'pen', 'color': '#243b80', 'width': .004,
            'points': [{'x': .1, 'y': .2, 'pressure': .1}, {'x': .4, 'y': .7, 'pressure': .9}]}


def edit(c, id, add=None, remove=None, page=1, variant=''):
    return c.post(f'/api/documents/document1/ink/{page}?variant={variant}',
                  json={'operation_id': id, 'add': add or [], 'remove': remove or []})


def test_ink_pressure_roundtrip_eraser_undo_and_retry(account):
    c, s = account
    a = stroke()
    assert edit(c, 'operation1', [a]).json() == {'revision': 1, 'strokes': [a]}
    assert edit(c, 'operation1', [a]).json()['revision'] == 1
    assert edit(c, 'operation2', [stroke('stroke0002')]).json()['revision'] == 2
    assert edit(c, 'operation3', remove=[a['id']]).status_code == 200
    # A response-lost retry after a later erase cannot resurrect the old stroke.
    result = edit(c, 'operation1', [a]).json()
    assert [v['id'] for v in result['strokes']] == ['stroke0002']
    assert result['revision'] == 3
    assert edit(c, 'operation4', [a]).status_code == 200  # deliberate undo
    assert len(c.get('/api/documents/document1/ink/1').json()['strokes']) == 2
    assert edit(c, 'operation1', [stroke('different1')]).status_code == 422
    # Persisted on disk, rather than in a global process/browser cache.
    app = FastAPI(); install(app, Store(s.root))
    assert len(TestClient(app).get('/api/documents/document1/ink/1').json()['strokes']) == 2


def test_ink_page_edition_and_account_isolation(account, tmp_path):
    c, s = account
    pdf = fitz.open(); pdf.new_page(); path = s.root / 'documents'; path.mkdir()
    pdf.save(path / 'document1.retypeset.pdf'); pdf.close()
    assert edit(c, 'original1', [stroke()]).status_code == 200
    assert c.get('/api/documents/document1/ink/2').json()['strokes'] == []
    assert c.get('/api/documents/document1/ink/1?variant=retypeset').json()['strokes'] == []
    assert edit(c, 'cleartext1', [stroke('clear0001')], variant='retypeset').status_code == 200
    assert c.get('/api/documents/document1/ink/1').json()['strokes'][0]['id'] == 'stroke0001'

    other = Store(tmp_path / 'other-account')
    app = FastAPI(); install(app, other); friend = TestClient(app)
    assert friend.get('/api/documents/document1/ink/1').status_code == 404
    assert edit(friend, 'spoofed01', [stroke()]).status_code == 404
    other.execute('INSERT INTO documents VALUES(?,?,?,?)', ('document1', 'other', 'other.pdf', dump([{}])))
    assert friend.get('/api/documents/document1/ink/1').json()['strokes'] == []
    assert edit(friend, 'friend001', [stroke('friend001')]).status_code == 200
    assert c.get('/api/documents/document1/ink/1').json()['strokes'][0]['id'] == 'stroke0001'


def test_hobby_renderer_roundtrip_retry_and_legacy_checksum(account):
    c, s = account
    legacy = stroke()
    # Simulate a pre-upgrade retry ledger entry. The old checksum has no renderer key.
    op = {'operation_id': 'legacyop1', 'add': [legacy], 'remove': []}
    checksum = hashlib.sha256(dump(op).encode()).hexdigest()
    s.execute('INSERT INTO ink_edits VALUES(?,?,?,?,?,?)',
              ('document1', 'original', 1, 'legacyop1', checksum, 1))
    assert edit(c, 'legacyop1', [legacy]).status_code == 200
    assert edit(c, 'legacyop2', [legacy]).json()['strokes'] == [legacy]
    hobby = stroke('hobbypen1') | {'renderer': 'hobby-v1'}
    result = edit(c, 'hobbyop01', [hobby]).json()
    assert result['strokes'] == [legacy, hobby]
    assert edit(c, 'hobbyop01', [hobby]).json()['revision'] == result['revision']
    assert edit(c, 'hobbyop01', [stroke('hobbypen1')]).status_code == 422
    app = FastAPI(); install(app, Store(s.root))
    assert TestClient(app).get('/api/documents/document1/ink/1').json()['strokes'] == [legacy, hobby]

@pytest.mark.parametrize('change', [
    {'width': -1}, {'width': float('inf')}, {'color': 'url(https://evil.test)'}, {'tool': 'script'},
    {'renderer': 'unknown-v9'},
    {'points': []}, {'points': [{'x': 2, 'y': .2, 'pressure': .5}]},
    {'points': [{'x': .2, 'y': .2, 'pressure': -1}]}, {'id': '../path'},
    {'points': [{'x': .2, 'y': .2, 'pressure': float('nan')}]},
])
def test_ink_validation_is_atomic(account, change):
    c, _ = account
    invalid = stroke('invalid01') | change
    r = c.post('/api/documents/document1/ink/1', content=json.dumps({'operation_id': 'invalid01', 'add': [invalid]}),
               headers={'Content-Type': 'application/json'})
    assert r.status_code == 422
    assert c.get('/api/documents/document1/ink/1').json() == {'revision': 0, 'strokes': []}


def test_ink_limits_invalid_page_and_cascade(account):
    c, s = account
    assert edit(c, 'outside01', [stroke()], page=0).status_code == 422
    assert edit(c, 'outside02', [stroke()], page=3).status_code == 422
    assert edit(c, 'outside03', [stroke()], variant='../../secret').status_code == 422
    assert c.post('/api/documents/document1/ink/1', content=b'x' * (2 * 1024 * 1024 + 1)).status_code == 413
    with s.connect() as db:
        db.executemany('INSERT INTO ink_strokes VALUES(?,?,?,?,?,?,?)',
                       [('document1', 'original', 1, f'limit{i:05}', dump(stroke(f'limit{i:05}')), 50, i) for i in range(2000)])
    assert edit(c, 'limitop01', [stroke('overflow1')]).status_code == 413
    assert s.one('SELECT count(*) AS n FROM ink_edits')['n'] == 0
    assert s.one('SELECT count(*) AS n FROM ink_strokes')['n'] == 2000
    assert edit(c, 'replace01', [stroke('overflow1')], ['limit00000']).status_code == 200
    s.execute('DELETE FROM documents WHERE id=?', ('document1',))
    for table in ('ink_strokes', 'ink_pages', 'ink_edits'):
        assert s.one(f'SELECT count(*) AS n FROM {table}')['n'] == 0


def test_account_quota_rejects_atomically_and_allows_erase(account, monkeypatch):
    import classroom.ink as ink
    c, s = account
    monkeypatch.setattr(ink, 'MAX_ACCOUNT_POINTS', 3)
    assert edit(c, 'quota0001', [stroke()]).status_code == 200
    assert edit(c, 'quota0002', [stroke('stroke0002')], page=2).status_code == 413
    assert c.get('/api/documents/document1/ink/2').json() == {'revision': 0, 'strokes': []}
    assert s.one('SELECT count(*) AS n FROM ink_edits')['n'] == 1
    assert edit(c, 'quota0003', remove=['stroke0001']).status_code == 200
    assert edit(c, 'quota0002', [stroke('stroke0002')], page=2).status_code == 200


def spread(id='spread0001', **change):
    """A stroke on the spread: from the page across the spine into the facing sheet."""
    return {'id': id, 'tool': 'pen', 'color': '#b42318', 'width': .004, 'renderer': 'hobby-v1', 'space': 'spread-v1',
            'points': [{'x': .8, 'y': .3, 'pressure': .4}, {'x': 1.05, 'y': .31, 'pressure': .5},
                       {'x': 1.6, 'y': .35, 'pressure': .6}, {'x': 1.95, 'y': .9, 'pressure': .3}]} | change


def test_spread_stroke_roundtrip_retry_and_isolation(account):
    c, s = account
    legacy, across = stroke(), spread()
    assert edit(c, 'pageop001', [legacy]).status_code == 200
    result = edit(c, 'spreadop1', [across]).json()
    assert result['strokes'] == [legacy, across]
    # a stroke of the page has no space, and the spread's keeps it
    assert 'space' not in result['strokes'][0]
    assert result['strokes'][1]['space'] == 'spread-v1'
    # a retry whose answer was lost changes nothing; the same id with other content is refused
    assert edit(c, 'spreadop1', [across]).json()['revision'] == result['revision']
    assert edit(c, 'spreadop1', [spread(points=[{'x': 1.5, 'y': .3, 'pressure': .4}])]).status_code == 422
    assert edit(c, 'spreadop1', [across | {'space': None}]).status_code == 422
    # the page's other pages and the other edition do not see it
    assert c.get('/api/documents/document1/ink/2').json()['strokes'] == []
    # it can be erased and written back, like any other
    assert edit(c, 'eraseop01', remove=[across['id']]).json()['strokes'] == [legacy]
    assert edit(c, 'undoop001', [across]).json()['strokes'] == [legacy, across]
    app = FastAPI(); install(app, Store(s.root))
    assert TestClient(app).get('/api/documents/document1/ink/1').json()['strokes'] == [legacy, across]


@pytest.mark.parametrize('change', [
    # beyond the page without saying it is on the spread
    {'space': None, 'points': [{'x': 1.2, 'y': .2, 'pressure': .5}]},
    {'space': None, 'renderer': None, 'points': [{'x': 1.0001, 'y': .2, 'pressure': .5}]},
    # beyond the spread, or below the page
    {'points': [{'x': 2.01, 'y': .2, 'pressure': .5}]},
    {'points': [{'x': 1.5, 'y': 1.01, 'pressure': .5}]},
    {'points': [{'x': -.01, 'y': .2, 'pressure': .5}]},
    # a space that does not exist
    {'space': 'spread-v2'}, {'space': 'page'},
])
def test_spread_range_is_checked_atomically(account, change):
    c, _ = account
    invalid = spread('invalid02') | change
    invalid = {k: v for k, v in invalid.items() if v is not None}
    r = c.post('/api/documents/document1/ink/1', content=json.dumps({'operation_id': 'invalid02', 'add': [invalid]}),
               headers={'Content-Type': 'application/json'})
    assert r.status_code == 422
    assert c.get('/api/documents/document1/ink/1').json() == {'revision': 0, 'strokes': []}


def test_spread_edge_and_legacy_checksum_unchanged(account):
    c, s = account
    # x = 1 is still on the page, x = 2 is the right edge of the spread
    assert edit(c, 'edgeop001', [stroke('edge00001') | {'points': [{'x': 1, 'y': 1, 'pressure': 0}]}]).status_code == 200
    assert edit(c, 'edgeop002', [spread('edge00002', points=[{'x': 2, 'y': 0, 'pressure': 1}])]).status_code == 200
    # an edit made before `space` existed has no such key in its checksum, so it can still be retried
    # (the checksum is of the edit as the server wrote it, keys in its order: the renderer before the points)
    base = stroke('legacy001')
    legacy = {k: base[k] for k in ('id', 'tool', 'color', 'width')} | {'renderer': 'hobby-v1', 'points': base['points']}
    op = {'operation_id': 'legacyop3', 'add': [legacy], 'remove': []}
    s.execute('INSERT INTO ink_edits VALUES(?,?,?,?,?,?)',
              ('document1', 'original', 1, 'legacyop3', hashlib.sha256(dump(op).encode()).hexdigest(), 1))
    assert edit(c, 'legacyop3', [legacy]).status_code == 200


def test_capabilities_say_what_the_server_takes(account):
    import classroom.ink as ink
    c, _ = account
    caps = c.get('/api/ink/capabilities').json()
    assert caps['version'] == 1
    assert 'spread-v1' in caps['spaces'] and 'page' in caps['spaces']
    assert caps['renderers'] == ['hobby-v1'] and caps['tools'] == ['pen', 'highlighter']
    assert caps['limits']['points_per_stroke'] == 8192
    assert caps['limits']['strokes_per_page'] == ink.MAX_PAGE_STROKES == 2000
    assert caps['limits']['points_per_account'] == ink.MAX_ACCOUNT_POINTS
    # it is not a document: the route that reads a page is not taken for it
    assert c.get('/api/documents/ink/ink/1').status_code == 404


def png(width=64, height=32):
    import struct
    import zlib

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    rows = b''.join(b'\x00' + b'\xff' * (width * 3) for _ in range(height))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))


def test_a_picture_of_handwriting_that_comes_with_a_question_is_checked():
    import base64
    from fastapi import HTTPException
    from classroom.ink import ink_image_value, INK_IMAGE_CHARS
    good = base64.b64encode(png()).decode()
    assert ink_image_value(None) is None
    assert ink_image_value(good) == 'data:image/png;base64,' + good
    for bad in ('', 5, ['x'], '这不是base64!', base64.b64encode(b'GIF89a' + b'0' * 40).decode(),
                base64.b64encode(png(8, 8)).decode(), base64.b64encode(png(5000, 20)).decode(),
                'A' * (INK_IMAGE_CHARS + 4)):
        with pytest.raises(HTTPException) as refused:
            ink_image_value(bad)
        assert refused.value.status_code == 422


def test_capabilities_say_whether_a_question_can_carry_handwriting(account, monkeypatch):
    c, _ = account
    for name in ('QWEN_MAX_API_KEY', 'DASHSCOPE_API_KEY', 'CLASSROOM_SELF_SERVICE', 'BOOK_USER_STRONG_KEY'):
        monkeypatch.delenv(name, raising=False)
    assert c.get('/api/ink/capabilities').json()['ask_image'] is False
    monkeypatch.setenv('QWEN_MAX_API_KEY', 'test-key')
    assert c.get('/api/ink/capabilities').json()['ask_image'] is True
