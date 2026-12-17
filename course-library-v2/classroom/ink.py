"""Account-local, edition/page anchored handwriting; additive, retry-safe edits."""
import base64
import binascii
import hashlib
import json
import time
from typing import Literal

import fitz
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .routing import max_key
from .store import dump

MAX_BODY = 2 * 1024 * 1024
MAX_POINTS = 100_000
MAX_PAGE_STROKES = 2000
MAX_ACCOUNT_STROKES = 50_000
MAX_ACCOUNT_POINTS = 2_000_000
ID = r'^[a-zA-Z0-9_-]{8,80}$'
# Coordinates are fractions of the page the request is for. By default a stroke lies on the page itself (x and y in
# 0..1). A stroke tagged `space: "spread-v1"` lies on the spread that page opens: x runs on from the page (0..1) across
# the spine into the facing sheet (1..2), y is still the page's height (0..1). A stroke may cross the spine.
SPREAD = 'spread-v1'
SPREAD_WIDTH = 2
# The reader's own writing, drawn into a picture, can go with a question for the model to read (see `ink_image_value`).
INK_IMAGE_CHARS = 1_400_000
INK_IMAGE_SIDE = (16, 4096)
PNG = b'\x89PNG\r\n\x1a\n'


def ink_image_value(value):
    """The picture of handwriting that comes with a question: a PNG as base64 text, no larger than the limits. Returns a
    data URL for the model, or None when there is no picture; anything else sent is refused, not skipped."""
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise HTTPException(422, '手写图片格式不正确。')
    if len(value) > INK_IMAGE_CHARS:
        raise HTTPException(422, '手写图片太大，请圈小一点。')
    try:
        raw = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(422, '手写图片格式不正确。') from None
    # the PNG signature, then the header chunk: 4 bytes of length, 'IHDR', width and height
    if len(raw) < 24 or raw[:8] != PNG or raw[12:16] != b'IHDR':
        raise HTTPException(422, '手写图片必须是 PNG。')
    width, height = int.from_bytes(raw[16:20], 'big'), int.from_bytes(raw[20:24], 'big')
    if not all(INK_IMAGE_SIDE[0] <= side <= INK_IMAGE_SIDE[1] for side in (width, height)):
        raise HTTPException(422, '手写图片的尺寸不对。')
    return 'data:image/png;base64,' + value


class Point(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    # Beyond 1 only for a stroke on the spread; Stroke checks that against its own space.
    x: float = Field(ge=0, le=SPREAD_WIDTH)
    y: float = Field(ge=0, le=1)
    pressure: float = Field(ge=0, le=1)


class Stroke(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    id: str = Field(pattern=ID)
    tool: Literal['pen', 'highlighter']
    color: Literal['#243b80', '#b42318', '#15803d', '#202124', '#f5b800']
    width: float = Field(ge=.0005, le=.03)
    renderer: Literal['hobby-v1'] | None = None
    space: Literal['spread-v1'] | None = None
    points: list[Point] = Field(min_length=1, max_length=8192)

    @model_validator(mode='after')
    def inside_its_space(self):
        right = SPREAD_WIDTH if self.space == SPREAD else 1
        if any(p.x > right for p in self.points):
            raise ValueError('stroke leaves its space')
        return self


class Edit(BaseModel):
    model_config = ConfigDict(extra='forbid')
    operation_id: str = Field(pattern=ID)
    add: list[Stroke] = Field(default_factory=list, max_length=64)
    remove: list[str] = Field(default_factory=list, max_length=512)


def install(app, store):
    router = APIRouter()

    def page_key(doc_id, page, variant):
        doc = store.one('SELECT * FROM documents WHERE id=?', (doc_id,))
        if not doc:
            raise HTTPException(404, '未找到这份资料。')
        if variant not in ('', 'original', 'retypeset'):
            raise HTTPException(422, '阅读版本无效。')
        variant = variant or 'original'
        if variant == 'retypeset':
            path = store.root / 'documents' / f'{doc_id}.retypeset.pdf'
            if not path.is_file():
                raise HTTPException(404, '清晰版尚未生成。')
            with fitz.open(path) as pdf:
                count = pdf.page_count
        else:
            count = len(json.loads(doc['pages'] or '[]'))
        if not 1 <= page <= count:
            raise HTTPException(422, '页码超出范围。')
        return doc_id, variant, page

    def snapshot(c, key):
        row = c.execute('SELECT revision FROM ink_pages WHERE doc_id=? AND variant=? AND page=?', key).fetchone()
        return {'revision': row[0] if row else 0, 'strokes': [json.loads(r[0]) for r in c.execute(
            'SELECT data FROM ink_strokes WHERE doc_id=? AND variant=? AND page=? ORDER BY created,id', key)]}

    @router.get('/api/ink/capabilities')
    async def capabilities():
        """What this server's handwriting takes, so a client can offer only that (an older server has no such route)."""
        # `ask_image`: a question can carry a picture of handwriting (`ink_image`), which only a model that sees images reads
        return {'version': 1, 'spaces': ['page', SPREAD], 'renderers': ['hobby-v1'], 'tools': ['pen', 'highlighter'],
                'ask_image': bool(max_key()),
                'limits': {'body_bytes': MAX_BODY, 'points_per_stroke': 8192, 'strokes_per_edit': 64,
                           'removals_per_edit': 512, 'strokes_per_page': MAX_PAGE_STROKES, 'points_per_page': MAX_POINTS,
                           'strokes_per_account': MAX_ACCOUNT_STROKES, 'points_per_account': MAX_ACCOUNT_POINTS}}

    @router.get('/api/documents/{doc_id}/ink/{page}')
    async def read(doc_id: str, page: int, variant: str = ''):
        key = page_key(doc_id, page, variant)
        with store.connect() as c:
            return snapshot(c, key)

    @router.post('/api/documents/{doc_id}/ink/{page}')
    async def edit(doc_id: str, page: int, request: Request, variant: str = ''):
        key = page_key(doc_id, page, variant)
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > MAX_BODY:
                raise HTTPException(413, '这次笔迹过大，请分段书写。')
        try:
            op = Edit.model_validate_json(raw)
            if not op.add and not op.remove:
                raise ValueError()
            import re
            if any(not re.fullmatch(ID, id) for id in op.remove):
                raise ValueError()
            if len({s.id for s in op.add}) != len(op.add) or set(op.remove) & {s.id for s in op.add}:
                raise ValueError()
        except ValueError:
            raise HTTPException(422, '笔迹格式无效。') from None
        # Omit the new optional field for legacy strokes so existing retry-ledger
        # checksums remain valid across this renderer upgrade.
        checksum = hashlib.sha256(dump(op.model_dump(exclude_none=True)).encode()).hexdigest()
        with store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            previous = c.execute('SELECT checksum FROM ink_edits WHERE doc_id=? AND variant=? AND page=? AND id=?',
                                 key + (op.operation_id,)).fetchone()
            if previous:
                if previous[0] != checksum:
                    raise HTTPException(422, '重复操作的内容不一致。')
                return snapshot(c, key)
            # Each worker owns one account database. No caller-controlled account/path is used.
            for id in op.remove:
                c.execute('DELETE FROM ink_strokes WHERE doc_id=? AND variant=? AND page=? AND id=?', key + (id,))
            now = time.time()
            for stroke in op.add:
                c.execute('INSERT INTO ink_strokes(doc_id,variant,page,id,data,points,created) VALUES(?,?,?,?,?,?,?) '
                          'ON CONFLICT(doc_id,variant,page,id) DO UPDATE SET data=excluded.data,points=excluded.points',
                          key + (stroke.id, dump(stroke.model_dump(exclude_none=True)), len(stroke.points), now))
            count, points = c.execute('SELECT count(*),COALESCE(sum(points),0) FROM ink_strokes '
                                     'WHERE doc_id=? AND variant=? AND page=?', key).fetchone()
            if count > MAX_PAGE_STROKES or points > MAX_POINTS:
                raise HTTPException(413, '这一页笔迹较多，请先擦除部分笔迹再继续。')
            total_count, total_points = c.execute('SELECT count(*),COALESCE(sum(points),0) FROM ink_strokes').fetchone()
            if total_count > MAX_ACCOUNT_STROKES or total_points > MAX_ACCOUNT_POINTS:
                raise HTTPException(413, '手写存储空间已满，请先擦除部分笔迹。')
            # Bound the retry ledger as well; never evict ids and silently replay old edits.
            if c.execute('SELECT count(*) FROM ink_edits').fetchone()[0] >= 500_000:
                raise HTTPException(413, '手写保存记录已满，请联系管理员。')
            c.execute('INSERT INTO ink_edits VALUES(?,?,?,?,?,?)', key + (op.operation_id, checksum, now))
            c.execute('INSERT INTO ink_pages VALUES(?,?,?,1) ON CONFLICT(doc_id,variant,page) DO UPDATE SET revision=revision+1', key)
            return snapshot(c, key)

    app.include_router(router)
