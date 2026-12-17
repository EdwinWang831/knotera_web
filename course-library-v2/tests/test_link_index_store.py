"""Account-root isolation and connection lifecycle for Store.link_index()."""
import sqlite3

import pytest

from classroom.link_engine import Ref
from classroom.store import Store


def test_link_index_is_lazy_and_persistent_under_account_root(tmp_path):
    store = Store(tmp_path / 'account')
    path = store.root / 'knowledge-links.sqlite3'
    assert not path.exists()
    with store.link_index() as links:
        links.touch('source.md', 0, 10, '[[target]]')
        links.touch('target.md', 1, 0, '')
    assert path.is_file()
    with pytest.raises(sqlite3.ProgrammingError):
        links.cx.execute('SELECT 1')
    with store.link_index() as reopened:
        assert reopened.backlinks('target.md') == [('source.md', 1)]
    assert store.one("SELECT name FROM sqlite_master WHERE name='forward_refs'") is None


def test_same_paths_in_two_account_roots_do_not_share_links_or_cache(tmp_path):
    owner, friend = Store(tmp_path / 'owner'), Store(tmp_path / 'friend')
    with owner.link_index() as a, friend.link_index() as b:
        a.touch('source.md', 0, 10, '[[secret]]')
        a.touch('secret.md', 1, 0, '')
        b.touch('source.md', 0, 0, '')
        assert a.backlinks('secret.md') == [('source.md', 1)]
        assert b.backlinks('secret.md') == []
        assert b.resolve('secret') == []
        assert b.cx.execute('SELECT count(*) FROM parsed_cache').fetchone()[0] == 1
        assert b.unresolved_all() == []


def test_store_forwards_versioned_custom_extractor_contract(tmp_path):
    store = Store(tmp_path)
    calls = []

    def extract(content, path):
        calls.append(path)
        return [Ref(content)] if content else []

    for _ in range(2):
        with store.link_index(extractor=extract, extractor_key='notes-v1') as links:
            links.touch('source.md', 0, 6, 'target')
    assert calls == ['source.md']


def test_custom_extractor_without_version_key_is_rejected(tmp_path):
    store = Store(tmp_path)
    with pytest.raises(ValueError):
        with store.link_index(extractor=lambda content, path: []):
            pass
    assert not (tmp_path / 'knowledge-links.sqlite3').exists()


def test_exception_closes_connection_without_partial_material_update(tmp_path):
    store = Store(tmp_path)
    with pytest.raises(ValueError):
        with store.link_index() as links:
            links.touch('source.md', 0, 10, '[[target]]')
            links.touch('bad.md', 1, 1, 'x', sha='incorrect')
    with pytest.raises(sqlite3.ProgrammingError):
        links.cx.execute('SELECT 1')
    with store.link_index() as links:
        assert links.resolve('bad') == []
        assert links.unresolved_all() == [
            {'link': 'target', 'sources': ['source.md'], 'count': 1},
        ]
