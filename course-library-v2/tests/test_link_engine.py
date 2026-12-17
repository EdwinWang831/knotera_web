"""classroom/link_engine.py 的行为与增量一致性回归测试。

运行：python3 -m pytest tests/test_link_engine.py -q
"""

import json
import random
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from classroom.link_engine import LinkEngine, Ref, content_sha, wikilink_extractor  # noqa: E402


def build(*docs: tuple[str, str], **kw) -> LinkEngine:
    """docs = (路径, 内容)；mtime/size 用递增序号模拟。"""

    eng = LinkEngine(**kw)
    for i, (path, content) in enumerate(docs):
        eng.touch(path, mtime=float(i), size=len(content), content=content)
    return eng


def test_forward_and_unresolved_basic():
    eng = build(
        ("a/定理.md", "见 [[测度]] 与 ![[图示.png]]，还有 [[不存在]]"),
        ("b/测度.md", "定义。"),
    )
    fwd = dict(eng.cx.execute("SELECT target, count FROM forward_refs WHERE doc='a/定理.md'"))
    assert fwd == {"b/测度.md": 1}
    unres = dict(
        eng.cx.execute("SELECT unit_text, count FROM unresolved_refs WHERE doc='a/定理.md'")
    )
    assert unres == {"图示.png": 1, "不存在": 1}      # embed 与 link 同计（iterateRefsForFile 合并两者）


def test_unique_basename_shortcut():
    eng = build(("a/笔记.md", "x"), ("b/其他.md", "y"))
    assert eng.resolve("笔记", "b/其他.md") == ["a/笔记.md"]


def test_ambiguity_prefers_same_folder_then_shortest():
    eng = build(
        ("d1/笔记.md", "x"),
        ("d2/笔记.md", "y"),
        ("very/deep/dir/笔记.md", "z"),
        ("src/读者.md", "看 [[笔记]]"),
    )
    # 源在 src/，无同目录候选 → 组内路径短者优先
    assert eng.resolve("笔记", "src/读者.md")[0] == "d1/笔记.md"
    # 源与候选同目录 → 同目录优先；歧义时返回全候选、取首个
    eng2 = build(
        ("d1/笔记.md", "x"),
        ("d2/笔记.md", "y"),
        ("d1/读者.md", "看 [[笔记]]"),
    )
    assert eng2.resolve("笔记", "d1/读者.md") == ["d1/笔记.md", "d2/笔记.md"]


def test_relative_and_absolute_links():
    eng = build(
        ("d1/源.md", "x"),
        ("d2/目标.md", "y"),
        ("根.md", "z"),
    )
    assert eng.resolve("../d2/目标.md", "d1/源.md") == ["d2/目标.md"]
    assert eng.resolve("/d2/目标.md", "d1/源.md") == ["d2/目标.md"]
    assert eng.resolve("/没有这个.md", "d1/源.md") == []      # 绝对路径未命中时停止


def test_subpath_stripped():
    eng = build(("a/目标.md", "x"), ("b/源.md", "[[目标#某标题]]"))
    assert eng.backlinks("a/目标.md") == [("b/源.md", 1)]     # 忽略链接中的子路径


def test_creation_flips_unresolved_to_forward():
    eng = build(("a/源.md", "提到 [[新概念]]"))
    assert eng.unresolved_all()[0]["link"] == "新概念"
    eng.touch("b/新概念.md", mtime=1.0, size=9, content="定义。")
    assert eng.backlinks("b/新概念.md") == [("a/源.md", 1)]
    assert eng.unresolved_all() == []


def test_rename_repoints_cache_but_links_follow_only_after_rewrite():
    """分层语义：metadataCache 改名只搬缓存+传播重解析；[[目标]] 按名解析故退回未解析。
    保持链接不断是上层职责。"""

    eng = build(("a/源.md", "见 [[目标]]"), ("b/目标.md", "x"))
    assert eng.backlinks("b/目标.md") == [("a/源.md", 1)]
    eng.rename("b/目标.md", "b/改名.md")
    assert eng.backlinks("b/目标.md") == []
    assert eng.backlinks("b/改名.md") == []                       # 图谱层：名字即身份
    assert {u["link"] for u in eng.unresolved_all()} == {"目标"}


def test_rename_with_content_rewrite_keeps_backlinks():
    """完整改名流程（= Obsidian vault.process + updateInternalLinks + 重新索引）：
    上层把引用文本一并改写后重新 touch，反链随之迁移。"""

    eng = build(("a/源.md", "见 [[目标]]"), ("b/目标.md", "x"))
    eng.rename("b/目标.md", "b/改名.md")
    eng.touch("a/源.md", mtime=1.0, size=11, content="见 [[改名]]")   # 模拟内容重写
    assert eng.backlinks("b/改名.md") == [("a/源.md", 1)]
    assert eng.unresolved_all() == []


def test_delete_restores_unresolved():
    eng = build(("a/源.md", "见 [[目标]]"), ("b/目标.md", "x"))
    eng.delete("b/目标.md")
    assert eng.backlinks("b/目标.md") == []
    unres = {u["link"] for u in eng.unresolved_all()}
    assert unres == {"目标"}                                   # 引用退回未解析表


def test_content_addressed_cache_reuse():
    eng = build(("a/同一.md", "内容一样"), ("b/同一.md", "内容一样"))
    n = eng.cx.execute("SELECT COUNT(*) FROM parsed_cache").fetchone()[0]
    assert n == 1                                              # 相同内容只解析一次（hash 寻址）
    assert eng.touch("a/同一.md", mtime=0.0, size=4, content="内容一样") == "reused"
    assert eng.touch("a/同一.md", mtime=9.0, size=4, content="内容一样") == "reused"


def test_cache_avoids_extraction_across_files_and_metadata_changes():
    calls = []

    def extract(content, path):
        calls.append(path)
        return wikilink_extractor(content, path)

    eng = LinkEngine(extractor=extract)
    body = "[[./目标]]"
    eng.touch("a/源.md", 0, len(body), body)
    eng.touch("b/源.md", 1, len(body), body)
    eng.touch("a/源.md", 2, len(body), body)
    eng.touch("a/目标.md", 3, 0, "")
    eng.touch("b/目标.md", 4, 0, "")
    assert calls == ["a/源.md", "a/目标.md"]
    assert eng.backlinks("a/目标.md") == [("a/源.md", 1)]
    assert eng.backlinks("b/目标.md") == [("b/源.md", 1)]


def test_content_wins_over_unchanged_stat_and_bad_sha_is_rejected():
    eng = build(("a.md", "[[X]]"), ("X.md", ""), ("Y.md", ""))
    eng.touch("a.md", 0, 5, "[[Y]]")
    assert eng.backlinks("X.md") == []
    assert eng.backlinks("Y.md") == [("a.md", 1)]
    before = snapshot(eng)
    try:
        eng.touch("a.md", 0, 5, "[[X]]", sha="wrong")
    except ValueError:
        pass
    else:
        raise AssertionError("hash mismatch accepted")
    assert snapshot(eng) == before


def test_suffix_and_relative_references_update_on_create_delete_and_rename():
    for ref in ("sub/目标", "./sub/目标", "../root/sub/目标"):
        eng = build(("source.md", f"[[{ref}]]"))
        eng.touch("root/sub/目标.md", 1, 0, "")
        assert eng.resolve(ref, "source.md") == ["root/sub/目标.md"]
        assert eng.backlinks("root/sub/目标.md") == [("source.md", 1)]
        eng.rename("root/sub/目标.md", "root/sub/其他.md")
        assert eng.backlinks("root/sub/目标.md") == []
        assert eng.unresolved_all()[0]["link"] == ref
        eng.rename("root/sub/其他.md", "root/sub/目标.md")
        assert eng.backlinks("root/sub/目标.md") == [("source.md", 1)]
        eng.delete("root/sub/目标.md")
        assert eng.backlinks("root/sub/目标.md") == []
        assert eng.unresolved_all()[0]["link"] == ref


def test_moving_source_recomputes_relative_and_self_links():
    eng = build(
        ("a/目标.md", ""), ("b/目标.md", ""),
        ("a/源.md", "[[./目标]] [[#标题]]"),
    )
    eng.rename("a/源.md", "b/源.md")
    assert eng.backlinks("a/目标.md") == []
    assert eng.backlinks("b/目标.md") == [("b/源.md", 1)]
    assert eng.backlinks("b/源.md") == [("b/源.md", 1)]
    assert eng.backlinks("a/源.md") == []


def test_new_ambiguous_candidate_can_change_existing_resolution():
    eng = build(("other/目标.md", ""), ("local/源.md", "[[目标]]"))
    assert eng.backlinks("other/目标.md") == [("local/源.md", 1)]
    eng.touch("local/目标.md", 2, 0, "")
    assert eng.backlinks("other/目标.md") == []
    assert eng.backlinks("local/目标.md") == [("local/源.md", 1)]
    eng.delete("local/目标.md")
    assert eng.backlinks("other/目标.md") == [("local/源.md", 1)]


def test_extractor_ignores_examples_and_supports_inline_local_markdown():
    body = r'''```md
[[围栏]]
```
~~~
[[另一围栏]]
~~~
    [[缩进]]
`[[行内]]` ``这里有 ` 和 [[行内二]]``
<!-- [[注释]] -->
\[[转义]]
[[正文|别名]] ![[附件.png]]
[链接](子目录/目标.md#标题 "说明")
![图片](<含 空格.png>) [括号](目标(一).md)
[转义括号](目标\(二\).md) [编码](%E4%B8%AD%E6%96%87.md)
[外部](https://example.com) [邮箱](mailto:a@b.com) [外部图](//example.com/a.png)
'''
    assert wikilink_extractor(body, "source.md") == [
        Ref("正文"), Ref("附件.png", "embed"), Ref("子目录/目标.md#标题"),
        Ref("含 空格.png", "embed"), Ref("目标(一).md"), Ref("目标(二).md"), Ref("中文.md"),
    ]


def test_unclosed_fence_and_unmatched_inline_backticks():
    assert wikilink_extractor("```\n[[隐藏]]", "x.md") == []
    assert wikilink_extractor("未闭合 ` [[正文]]", "x.md") == [Ref("正文")]
    # 行内代码不跨段落，不会把两段之间的链接当作代码。
    assert wikilink_extractor("单个 ` 符号\n\n[[中间]]\n\n另一个 ` 符号", "x.md") == [Ref("中间")]


def test_extractor_keeps_links_in_nested_lists_and_continuations():
    body = (
        "- 主题\n\t- Tab 缩进 [[测度]]\n    - 空格缩进 [[积分]]\n"
        "段落第一行\n    续行 [[极限]]\n\n- 列表项\n\n    列表项段落 [[级数]]\n"
    )
    assert wikilink_extractor(body, "x.md") == [Ref("测度"), Ref("积分"), Ref("极限"), Ref("级数")]


def test_extractor_hides_indented_code_in_lists_and_after_blank_lines():
    body = (
        "段落\n\n    [[缩进代码]]\n\n- 项\n\n      [[项内代码]]\n"
        "- 项二\n    ```\n    [[项内围栏]]\n    ```\n  正文 [[保留]]\n"
    )
    assert wikilink_extractor(body, "x.md") == [Ref("保留")]


def test_html_comments_and_inline_code_take_effect_in_order():
    assert wikilink_extractor("用 `<!--` 开始注释。参见 [[HTML]]\n", "x.md") == [Ref("HTML")]
    assert wikilink_extractor("行内未闭合 <!-- 不是注释 [[正文]]\n", "x.md") == [Ref("正文")]
    assert wikilink_extractor("[[前]]\n<!-- 未闭合的注释块\n[[后]]\n", "x.md") == [Ref("前")]
    assert wikilink_extractor("<!-- 多行\n[[注释内]]\n--> [[注释后]]", "x.md") == [Ref("注释后")]


def test_table_alias_with_escaped_pipe():
    assert wikilink_extractor("| [[目标\\|别名]] | x |\n", "x.md") == [Ref("目标")]


def test_suffix_match_respects_path_segments():
    eng = build(("src/源.md", "[[sub/目标]]"), ("root/xsub/目标.md", ""))
    assert eng.resolve("sub/目标", "src/源.md") == []
    assert eng.backlinks("root/xsub/目标.md") == []
    eng.touch("root/sub/目标.md", 9, 0, "")
    assert eng.backlinks("root/sub/目标.md") == [("src/源.md", 1)]


def test_equal_length_candidates_tie_break_by_path_not_row_order():
    for reverse in (0, 1):
        eng = LinkEngine()
        eng.cx.execute(f"PRAGMA reverse_unordered_selects={reverse}")
        for path in ("课程B/第一章.md", "课程A/第一章.md", "笔记/读者.md"):
            eng.touch(path, 0, 0, "[[第一章]]" if path.startswith("笔记") else "")
        assert eng.resolve("第一章", "笔记/读者.md") == ["课程A/第一章.md", "课程B/第一章.md"]
        assert eng.backlinks("课程A/第一章.md") == [("笔记/读者.md", 1)]


def snapshot(eng):
    return {
        table: eng.cx.execute(f"SELECT * FROM {table} ORDER BY 1,2").fetchall()
        for table in ("forward_refs", "unresolved_refs")
    }


def test_incremental_graph_matches_full_rebuild_after_mutations():
    """独立全量重建作为 oracle，覆盖增删、同名优先级、源移动及目标改名。"""
    rng = random.Random(230)
    paths = [f"{d}/{n}.md" for d in ("a", "b", "deep/sub") for n in ("目标", "源", "其他")]
    bodies = ("", "[[目标]]", "[[./目标]] [[#标题]]", "[[sub/目标]] [[不存在]]", "[[../b/其他]]", "[[源]] [[目标]]")
    docs = {}
    eng = LinkEngine()
    for step in range(100):
        op = rng.choice(("touch", "touch", "delete", "rename"))
        path = rng.choice(paths)
        if op == "touch":
            body = rng.choice(bodies)
            docs[path] = body
            eng.touch(path, step, len(body), body)
        elif op == "delete":
            docs.pop(path, None)
            eng.delete(path)
        else:
            new = rng.choice(paths)
            if path not in docs or new in docs:
                continue
            docs[new] = docs.pop(path)
            eng.rename(path, new)
        rebuilt = build(*sorted(docs.items()))
        # 所有目标已存在后逐文档重新索引，oracle 不依赖增量传播是否正确。
        for p, body in sorted(docs.items()):
            rebuilt.touch(p, step, len(body), body)
        assert snapshot(eng) == snapshot(rebuilt), (step, op, path)
        rebuilt.close()


def test_write_failure_rolls_back_graph_and_fingerprints():
    eng = build(("source.md", "[[target]]"))
    before = snapshot(eng)
    original = eng._resolve_refs

    def fail_related(doc, *args):
        if doc == "source.md":
            raise RuntimeError("injected failure")
        original(doc, *args)

    eng._resolve_refs = fail_related
    try:
        eng.touch("target.md", 1, 0, "")
    except RuntimeError:
        pass
    else:
        raise AssertionError("injected failure did not run")
    assert not eng._has_path("target.md")
    assert snapshot(eng) == before
    assert eng.cx.execute("SELECT count(*) FROM parsed_cache").fetchone()[0] == 1


def test_rename_and_delete_failures_roll_back_entire_operation():
    for action in ("rename", "delete"):
        eng = build(("source.md", "[[target]]"), ("target.md", ""))
        before = snapshot(eng)
        fingerprints = eng.cx.execute("SELECT * FROM material_fingerprint ORDER BY path").fetchall()
        original = eng._resolve_refs

        def fail_related(doc, *args):
            if doc == "source.md":
                raise RuntimeError("injected failure")
            original(doc, *args)

        eng._resolve_refs = fail_related
        try:
            if action == "rename":
                eng.rename("target.md", "new.md")
            else:
                eng.delete("target.md")
        except RuntimeError:
            pass
        else:
            raise AssertionError("injected failure did not run")
        assert snapshot(eng) == before
        assert eng.cx.execute("SELECT * FROM material_fingerprint ORDER BY path").fetchall() == fingerprints
        assert not eng.cx.in_transaction


def test_persistent_cache_and_extractor_version_upgrade():
    with tempfile.TemporaryDirectory() as directory:
        db = str(Path(directory) / "links.sqlite")
        calls = []

        def extract(content, path):
            calls.append(path)
            return wikilink_extractor(content, path)

        eng = LinkEngine(db, extractor=extract, extractor_key="v1")
        eng.touch("source.md", 0, 5, "[[X]]")
        eng.close()
        eng = LinkEngine(db, extractor=extract, extractor_key="v1")
        assert eng.touch("source.md", 0, 5, "[[X]]") == "reused"
        assert len(calls) == 1
        eng.close()
        eng = LinkEngine(db, extractor=extract, extractor_key="v2")
        assert eng.touch("source.md", 0, 5, "[[X]]") == "parsed"
        assert len(calls) == 2
        eng.close()


def test_legacy_database_migration_reparses_with_new_extractor():
    with tempfile.TemporaryDirectory() as directory:
        db = str(Path(directory) / "links.sqlite")
        cx = sqlite3.connect(db)
        cx.executescript('''
            CREATE TABLE material_fingerprint(path TEXT PRIMARY KEY, mtime REAL, size INT, content_sha TEXT);
            CREATE TABLE parsed_cache(content_sha TEXT PRIMARY KEY, refs_json TEXT);
        ''')
        body = "`[[假链接]]` [[真链接]]"
        sha = content_sha(body)
        cx.execute("INSERT INTO material_fingerprint VALUES(?,?,?,?)", ("source.md", 0, len(body), sha))
        cx.execute("INSERT INTO parsed_cache VALUES(?,?)", (sha, json.dumps([("假链接", "link"), ("真链接", "link")])))
        cx.commit()
        cx.close()
        eng = LinkEngine(db)
        assert eng.touch("source.md", 0, len(body), body) == "parsed"
        assert [u["link"] for u in eng.unresolved_all()] == ["真链接"]
        eng.close()


def test_index_from_previous_schema_backfills_lookup_keys():
    with tempfile.TemporaryDirectory() as directory:
        db = str(Path(directory) / "links.sqlite")
        eng = LinkEngine(db)
        eng.touch("source.md", 0, 10, "[[target]]")
        eng.close()
        cx = sqlite3.connect(db)
        cx.execute("DROP TABLE ref_keys")
        cx.commit()
        cx.close()
        eng = LinkEngine(db)
        eng.touch("target.md", 1, 0, "")
        assert eng.backlinks("target.md") == [("source.md", 1)]
        eng.close()


def test_opening_current_index_does_not_wait_for_a_writer():
    with tempfile.TemporaryDirectory() as directory:
        db = str(Path(directory) / "links.sqlite")
        eng = LinkEngine(db)
        eng.touch("source.md", 0, 10, "[[target]]")
        eng.touch("target.md", 1, 0, "")
        eng.close()
        writer = sqlite3.connect(db)
        writer.execute("BEGIN IMMEDIATE")
        try:
            reader = LinkEngine(db, timeout=0.1)
            assert reader.backlinks("target.md") == [("source.md", 1)]
            reader.close()
        finally:
            writer.rollback()
            writer.close()


def test_touch_rechecks_existence_inside_its_write_transaction():
    """提取（可能是模型调用）期间同一路径被并发删除：写回时按新文档传播。"""

    with tempfile.TemporaryDirectory() as directory:
        db = str(Path(directory) / "links.sqlite")
        first = LinkEngine(db)
        first.touch("source.md", 0, 10, "[[target]]")
        first.touch("target.md", 1, 2, "v1")
        other = LinkEngine(db)

        def extract(content, path):
            other.delete(path)
            return wikilink_extractor(content, path)

        slow = LinkEngine(db, extractor=extract, extractor_key="race")
        slow.touch("target.md", 2, 2, "v2")
        assert slow.backlinks("target.md") == [("source.md", 1)]
        assert slow.unresolved_all() == []
        for eng in (first, other, slow):
            eng.close()


def test_propagation_only_reresolves_documents_that_looked_up_the_name():
    eng = build(*[(f"无关/{i}.md", f"[[其他{i}]]") for i in range(30)], ("源.md", "[[目标]] [[sub/目标]]"))
    seen = []
    original = eng._resolve_refs

    def spy(doc, *args):
        seen.append(doc)
        original(doc, *args)

    eng._resolve_refs = spy
    eng.touch("x/sub/目标.md", 99, 0, "")
    assert sorted(seen) == ["x/sub/目标.md", "源.md"]
    assert eng.backlinks("x/sub/目标.md") == [("源.md", 2)]


def test_rename_onto_existing_path_is_rejected_without_changes():
    eng = build(("a.md", "[[b]]"), ("b.md", ""), ("c.md", ""))
    before = snapshot(eng)
    try:
        eng.rename("c.md", "b.md")
    except ValueError:
        pass
    else:
        raise AssertionError("rename onto an existing path accepted")
    assert snapshot(eng) == before
    assert eng._paths() == ["a.md", "b.md", "c.md"]


def test_prune_cache_drops_versions_no_document_uses():
    eng = build(("a.md", "[[x]]"))
    eng.touch("a.md", 1, 5, "[[y]]")
    assert eng.cx.execute("SELECT count(*) FROM parsed_cache").fetchone()[0] == 2
    assert eng.prune_cache() == 1
    assert eng.touch("a.md", 1, 5) == "reused"
    assert [u["link"] for u in eng.unresolved_all()] == ["y"]


def test_query_surface():
    eng = build(
        ("a/孤岛.md", "谁也不理我"),
        ("b/枢纽.md", "链向 [[c/端点]]"),
        ("c/端点.md", "x"),
    )
    assert eng.orphans() == ["a/孤岛.md", "b/枢纽.md"]        # 均无入链
    assert eng.deadends() == ["a/孤岛.md", "c/端点.md"]       # 均无出链
    eng.touch("d/未完.md", mtime=3.0, size=5, content="[[空白]]")
    assert [s["link"] for s in eng.suggestions()] == ["空白"]  # 未解析键=补全候选


if __name__ == "__main__":  # 无 pytest 环境时直跑：python3 tests/test_link_engine.py
    import traceback

    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"  ok  {name}")
            except AssertionError:
                failed += 1
                print(f"FAIL  {name}")
                traceback.print_exc()
    raise SystemExit(1 if failed else 0)
