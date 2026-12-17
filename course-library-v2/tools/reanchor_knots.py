"""Anchor the signals already in a library to its knots, once, after upgrading to knot-anchored signals.

    python tools/reanchor_knots.py --data .classroom-data            # every subject
    python tools/reanchor_knots.py --data .classroom-data --dry-run  # count only, change nothing

New signals are anchored as they are written, and a subject's live signals again whenever its knots change.
Signals from before that keep no knot until then; this anchors every subject's now, and gives retired ones
(history) the knot they fall on so the days they record count when a knot loosens with time. Run it with the
server stopped, or for a beta account, on that account's data directory. No model is called.
"""
import argparse
import os
import sys
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
parser.add_argument('--data', required=True, help='the data directory (CLASSROOM_DATA_DIR)')
parser.add_argument('--dry-run', action='store_true', help='report what would change and roll it back')
args = parser.parse_args()
data = Path(args.data).resolve()
if not (data / 'classroom.sqlite3').is_file():
    sys.exit(f'{data} has no classroom.sqlite3')
os.environ.update(CLASSROOM_DATA_DIR=str(data), DISCOVER_AUTO='0', DISCOVER_WEB_SEARCH='0')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import shutil
import tempfile

if args.dry_run:
    # Work on a copy, so nothing in the library is touched.
    copy = Path(tempfile.mkdtemp(prefix='reanchor-'))
    shutil.copy2(data / 'classroom.sqlite3', copy / 'classroom.sqlite3')
    os.environ['CLASSROOM_DATA_DIR'] = str(copy)

from classroom import api  # noqa: E402

count = lambda sql, *v: api.store.one(sql, v)['n']
total = 0
for s in api.store.rows('SELECT id, name FROM library_subjects ORDER BY created'):
    before = count('SELECT count(*) n FROM signals WHERE subject_id=? AND knot_id IS NOT NULL', s['id'])
    changed = api.knots_runtime['reanchor'](s['id'], backfill=True)
    after = count('SELECT count(*) n FROM signals WHERE subject_id=? AND knot_id IS NOT NULL', s['id'])
    signals = count('SELECT count(*) n FROM signals WHERE subject_id=?', s['id'])
    knots = count('SELECT count(*) n FROM knots WHERE subject_id=?', s['id'])
    total += changed
    print(f'{s["name"]}: {knots} 个结，{signals} 条信号，锚在结上的 {before} → {after}（改了 {changed} 条）')
print(('（试运行，没有写入）' if args.dry_run else '') + f'共改 {total} 条')
