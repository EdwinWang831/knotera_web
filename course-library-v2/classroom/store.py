import json
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Literal, get_args


MaterialCategory = Literal['textbook', 'board', 'slides', 'handout', 'exercise', 'notes', 'article', 'other']
MATERIAL_CATEGORIES = get_args(MaterialCategory)
CATEGORY_CHECK = 'category IN (' + ','.join(repr(k) for k in MATERIAL_CATEGORIES) + ')'


def material_category(category, page_count):
    # Preserve existing labels for legacy materials until the user chooses a category.
    return category or ('textbook' if page_count > 60 else 'slides')


def dump(value):
    return json.dumps(value, ensure_ascii=False)


SCHEMA = '''
CREATE TABLE IF NOT EXISTS ink_pages(doc_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
 variant TEXT NOT NULL,page INTEGER NOT NULL,revision INTEGER NOT NULL,PRIMARY KEY(doc_id,variant,page));
CREATE TABLE IF NOT EXISTS ink_strokes(doc_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
 variant TEXT NOT NULL,page INTEGER NOT NULL,id TEXT NOT NULL,data TEXT NOT NULL,points INTEGER NOT NULL,created REAL NOT NULL,
 PRIMARY KEY(doc_id,variant,page,id));
CREATE TABLE IF NOT EXISTS ink_edits(doc_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
 variant TEXT NOT NULL,page INTEGER NOT NULL,id TEXT NOT NULL,checksum TEXT NOT NULL,created REAL NOT NULL,
 PRIMARY KEY(doc_id,variant,page,id));
CREATE TABLE IF NOT EXISTS model_daily_calls(day TEXT NOT NULL,provider TEXT NOT NULL,calls INTEGER NOT NULL,PRIMARY KEY(day,provider));
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS ask_executions(id TEXT PRIMARY KEY,doc_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
 request TEXT NOT NULL,status TEXT NOT NULL,stage TEXT,trace TEXT NOT NULL DEFAULT '{}',result TEXT,error TEXT,created REAL,updated REAL);

CREATE TABLE IF NOT EXISTS documents(id TEXT PRIMARY KEY,name TEXT,path TEXT,pages TEXT);
CREATE TABLE IF NOT EXISTS translation_tasks(id TEXT PRIMARY KEY,doc_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,request TEXT NOT NULL,status TEXT NOT NULL,result TEXT,error TEXT NOT NULL DEFAULT '',updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS translation_chunks(id TEXT PRIMARY KEY,doc_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,data TEXT NOT NULL,created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS translation_cache(id TEXT PRIMARY KEY,doc_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,data TEXT NOT NULL,created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS translation_terms(doc_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,target TEXT NOT NULL,data TEXT NOT NULL,PRIMARY KEY(doc_id,target));
CREATE TABLE IF NOT EXISTS library_subjects(id TEXT PRIMARY KEY,name TEXT NOT NULL,created REAL);
CREATE TABLE IF NOT EXISTS library_materials(id TEXT PRIMARY KEY,subject_id TEXT NOT NULL REFERENCES library_subjects(id),document_id TEXT NOT NULL REFERENCES documents(id),title TEXT NOT NULL,created REAL,UNIQUE(subject_id,document_id));
CREATE TABLE IF NOT EXISTS library_inbox(id TEXT PRIMARY KEY,document_id TEXT NOT NULL UNIQUE REFERENCES documents(id),material_id TEXT,confirmation TEXT,created REAL);
CREATE TABLE IF NOT EXISTS library_metadata(material_id TEXT PRIMARY KEY REFERENCES library_materials(id),chapter TEXT NOT NULL DEFAULT '',organization TEXT NOT NULL DEFAULT '{}');
-- Where a captured article or PDF came from (classroom/capture.py): its address and what the page said about itself.
CREATE TABLE IF NOT EXISTS library_sources(document_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
  url TEXT NOT NULL, data TEXT NOT NULL DEFAULT '{}', captured REAL NOT NULL);
CREATE INDEX IF NOT EXISTS library_sources_url ON library_sources(url);
-- 发现 (classroom/discover.py): followed sources, the candidates they and captured articles turn up, and the reader's verdicts.
CREATE TABLE IF NOT EXISTS discover_sources(id TEXT PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL UNIQUE, kind TEXT NOT NULL,
  feed TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, seen TEXT NOT NULL DEFAULT '[]', checked REAL, error TEXT NOT NULL DEFAULT '', added REAL NOT NULL);
CREATE TABLE IF NOT EXISTS discover_items(id TEXT PRIMARY KEY, url TEXT NOT NULL UNIQUE, title TEXT NOT NULL DEFAULT '', data TEXT NOT NULL DEFAULT '{}',
  via TEXT NOT NULL DEFAULT '{}', found REAL NOT NULL, status TEXT NOT NULL DEFAULT 'new', score REAL, reason TEXT NOT NULL DEFAULT '', picked REAL, decided REAL);
CREATE INDEX IF NOT EXISTS discover_items_status ON discover_items(status, found);
CREATE TABLE IF NOT EXISTS discover_followed(document_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE, links REAL, related REAL);
CREATE TABLE IF NOT EXISTS discover_settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS library_folders(id TEXT PRIMARY KEY,subject_id TEXT NOT NULL REFERENCES library_subjects(id),name TEXT NOT NULL,created REAL);
CREATE TABLE IF NOT EXISTS question_bin(id TEXT PRIMARY KEY,document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,payload TEXT NOT NULL,trashed_at REAL);
CREATE TABLE IF NOT EXISTS question_bin_asks(ask_id INTEGER PRIMARY KEY,question_id TEXT NOT NULL REFERENCES question_bin(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,document_id TEXT,record_id TEXT,title TEXT,
  mode TEXT,start REAL,end REAL,status TEXT,phase TEXT,progress TEXT,data TEXT,error TEXT,
  approved INTEGER DEFAULT 0,created REAL,updated REAL);
CREATE TABLE IF NOT EXISTS segments(id TEXT PRIMARY KEY,job_id TEXT,start REAL,end REAL,
  raw TEXT,raw_text TEXT,text TEXT,pages TEXT DEFAULT '[]',analysis TEXT,status TEXT DEFAULT 'pending',
  manual INTEGER DEFAULT 0,revision INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS revisions(id INTEGER PRIMARY KEY,job_id TEXT,segment_id TEXT,
  before TEXT,after TEXT,created REAL,kind TEXT);

-- Learning memory (classroom/memory.py): reading state, events, signals, asks, profile.
CREATE TABLE IF NOT EXISTS reader_state(doc_id TEXT PRIMARY KEY, data TEXT NOT NULL, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS memory_events(id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL, kind TEXT NOT NULL, doc_id TEXT, page INTEGER, payload TEXT NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS memory_events_ts ON memory_events(ts);
CREATE TABLE IF NOT EXISTS signals(id INTEGER PRIMARY KEY AUTOINCREMENT,
  src TEXT UNIQUE NOT NULL, subject_id TEXT, doc_id TEXT, page INTEGER,
  concept TEXT, kind TEXT NOT NULL, weight REAL DEFAULT 1,
  evidence TEXT NOT NULL DEFAULT '{}', created REAL NOT NULL,
  valid_from REAL NOT NULL, valid_until REAL);
CREATE INDEX IF NOT EXISTS signals_subject ON signals(subject_id, kind);
CREATE TABLE IF NOT EXISTS ask_log(id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL, doc_id TEXT, page INTEGER, selection TEXT, question TEXT,
  answer TEXT, cites TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS ask_runs(ask_id INTEGER PRIMARY KEY REFERENCES ask_log(id) ON DELETE CASCADE,
  context TEXT NOT NULL,validation TEXT NOT NULL,elapsed_ms INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS ask_reviews(ask_id INTEGER PRIMARY KEY REFERENCES ask_log(id) ON DELETE CASCADE,
  status TEXT NOT NULL, issues TEXT NOT NULL DEFAULT '[]', revised_by INTEGER, trace TEXT NOT NULL DEFAULT '{}',
  created REAL NOT NULL, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS ask_visuals(ask_id INTEGER PRIMARY KEY REFERENCES ask_log(id) ON DELETE CASCADE,
  status TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', caption TEXT NOT NULL DEFAULT '', code TEXT NOT NULL DEFAULT '',
  error TEXT NOT NULL DEFAULT '', repairs INTEGER NOT NULL DEFAULT 0, decision REAL, trace TEXT NOT NULL DEFAULT '{}',
  created REAL NOT NULL, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS ask_choices(ask_id INTEGER NOT NULL REFERENCES ask_log(id) ON DELETE CASCADE,
  item TEXT NOT NULL, choice INTEGER NOT NULL, correct INTEGER NOT NULL, created REAL NOT NULL, PRIMARY KEY(ask_id, item));
CREATE TABLE IF NOT EXISTS profile(subject_id TEXT PRIMARY KEY,
  beliefs TEXT NOT NULL DEFAULT '[]', summary TEXT DEFAULT '',
  consumed_id INTEGER NOT NULL DEFAULT 0, updated REAL NOT NULL DEFAULT 0,
  distilling INTEGER NOT NULL DEFAULT 0);
'''

# Columns added after their table first shipped. Existing databases gain them
# on start; append new entries here rather than editing the CREATE statements.
ADDED_COLUMNS = [
    ('segments', 'review', 'TEXT'),
    ('library_materials', 'folder_id', 'TEXT'),
    ('library_materials', 'trashed_at', 'REAL'),
    ('library_materials', 'category', f'TEXT CHECK({CATEGORY_CHECK})'),
    # Existing asks keep their question status; new asks are history until explicitly saved.
    ('ask_log', 'is_question', 'INTEGER NOT NULL DEFAULT 1'),
    ('ask_log', 'reader_context', "TEXT NOT NULL DEFAULT '{}'"),
    ('ask_log', 'parent_id', 'INTEGER'),
    # Processing started from a filed material: {"material_id": ...}; filed back automatically when done.
    ('library_inbox', 'target', 'TEXT'),
    # The knot (classroom/knots.py) a signal is anchored to; `concept` stays its name, or the nearest knowledge point.
    ('signals', 'knot_id', 'TEXT'),
]


def allow_material_categories(c):
    """Expand SQLite's category constraint, retaining rows, columns, indexes and triggers."""
    sql = c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='library_materials'").fetchone()[0]
    if all(repr(k) in sql for k in MATERIAL_CATEGORIES):
        return
    ddl, count = re.subn(r"category\s+IN\s*\([^)]*\)", CATEGORY_CHECK, sql, flags=re.I)
    if count != 1:
        raise RuntimeError('Unrecognised library category constraint')
    ddl = re.sub(r'^(CREATE TABLE(?: IF NOT EXISTS)?\s+)(?:"library_materials"|library_materials)',
                 r'\1library_materials_new', ddl, count=1, flags=re.I)
    columns = ','.join('"' + r['name'].replace('"', '""') + '"' for r in c.execute('PRAGMA table_info(library_materials)'))
    schema = [r[0] for r in c.execute("SELECT sql FROM sqlite_master WHERE tbl_name='library_materials' AND type IN ('index','trigger') AND sql IS NOT NULL")]
    c.commit()
    c.execute('PRAGMA foreign_keys=OFF')
    try:
        c.execute('BEGIN IMMEDIATE')
        c.execute(ddl)
        c.execute(f'INSERT INTO library_materials_new({columns}) SELECT {columns} FROM library_materials')
        c.execute('DROP TABLE library_materials')
        c.execute('ALTER TABLE library_materials_new RENAME TO library_materials')
        for statement in schema:
            c.execute(statement)
        if c.execute('PRAGMA foreign_key_check').fetchall():
            raise RuntimeError('library_materials rebuild would break foreign keys')
        c.commit()
    except BaseException:
        c.rollback()
        raise
    finally:
        c.execute('PRAGMA foreign_keys=ON')


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / 'classroom.sqlite3'
        with self.connect() as c:
            c.executescript(SCHEMA)
            for table, column, ddl in ADDED_COLUMNS:
                if column not in {r['name'] for r in c.execute(f'PRAGMA table_info({table})')}:
                    c.execute(f'ALTER TABLE {table} ADD COLUMN {column} {ddl}')
            c.execute('CREATE INDEX IF NOT EXISTS signals_knot ON signals(knot_id)')
            allow_material_categories(c)

    @contextmanager
    def connect(self):
        c = sqlite3.connect(self.path, timeout=20)
        c.row_factory = sqlite3.Row
        c.execute('PRAGMA foreign_keys=ON')
        try:
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()

    def execute(self, sql, values=()):
        with self.connect() as c:
            return c.execute(sql, values).rowcount

    @contextmanager
    def link_index(self, *, extractor=None, extractor_key=None):
        """Open this user's derived link index; each call owns and closes its connection.

        Created lazily under the same account data root as classroom.sqlite3.
        Callers supply explicit references; see KNOWLEDGE_LINKS.md for lifecycle
        and extractor contracts before indexing reader/material data.
        """
        from .link_engine import LinkEngine

        if extractor is not None and not extractor_key:
            # Without a version key every open gets a fresh cache namespace: the persistent
            # index would re-extract every document and keep the stale rows forever.
            raise ValueError('custom link extractors need an extractor_key')
        index = LinkEngine(
            str(self.root / 'knowledge-links.sqlite3'),
            extractor=extractor,
            extractor_key=extractor_key,
        )
        try:
            yield index
        finally:
            index.close()

    def rows(self, sql, values=()):
        with self.connect() as c:
            return [dict(r) for r in c.execute(sql, values).fetchall()]

    def one(self, sql, values=()):
        rows = self.rows(sql, values)
        return rows[0] if rows else None

    def job(self, id):
        row = self.one('SELECT * FROM jobs WHERE id=?', (id,))
        if row:
            row['data'] = json.loads(row['data'] or '{}')
            row['progress'] = json.loads(row['progress'] or '{}')
        return row

    def document(self, id):
        row = self.one('SELECT * FROM documents WHERE id=?', (id,))
        if row:
            row['pages'] = json.loads(row['pages'])
        return row

    def segments(self, id):
        rows = self.rows('SELECT * FROM segments WHERE job_id=? ORDER BY start', (id,))
        for r in rows:
            for k in ('raw', 'analysis', 'pages', 'review'):
                r[k] = json.loads(r[k]) if r[k] else ([] if k == 'pages' else None)
        return rows

    def update_job(self, id, **fields):
        allowed = {'status','phase','progress','data','error','approved','start','end'}
        if not fields.keys() <= allowed:
            raise ValueError('Unknown job field')
        fields = {k: dump(v) if k in ('data','progress') else v for k,v in fields.items()}
        fields['updated'] = time.time()
        self.execute('UPDATE jobs SET '+','.join(k+'=?' for k in fields)+' WHERE id=?', (*fields.values(), id))
