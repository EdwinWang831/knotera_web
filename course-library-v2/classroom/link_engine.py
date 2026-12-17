"""受 Obsidian 启发的文件级引用索引，使用 Store.link_index() 按用户数据目录打开。

索引以文档的逻辑路径为键。ref_keys 记录每篇文档解析时查过的文件名，
用于定位受文件增删和改名影响的引用。接入边界见 ../docs/KNOWLEDGE_LINKS.md。

  1. 反链不物化   —— 只存正向计数表，backlinks() 永远即时求逆
  2. 内容寻址缓存 —— 解析产物按提取器版本+content_sha 存取
  3. 四级名称解析 —— 全名唯一直达 → ./..相对 → 绝对 → 后缀+同目录优先+短者优先
  4. 变更传播     —— 目标增删改只重算引用它的文档（update_related）
  5. 提取器可插拔 —— 调用方可提供返回原始引用的提取器

仅用标准库。db 可传 ':memory:' 或文件路径。
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Callable, Iterable, Iterator, Optional
from urllib.parse import unquote

DEFAULT_EXT = ".md"
EXTRACTOR_KEY = "markdown-links-v3"

_FENCE = re.compile(r"[ \t]*(`{3,}|~{3,})(.*)")
_LIST_ITEM = re.compile(r"([ \t]*(?:[-+*]|\d{1,9}[.)]))([ \t]+|$)")
_HEADING = re.compile(r" {0,3}#{1,6}(?:[ \t]|$)")
_BACKTICKS = re.compile(r"`+")
_BLANK_LINE = re.compile(r"\n[ \t\r]*\n")


@dataclass(frozen=True)
class Ref:
    """一条引用。text 为原始链接文本（可含 ``#`` 子路径），kind 区分 link/embed。"""

    text: str
    kind: str = "link"


Extractor = Callable[[str, str], list[Ref]]


def content_sha(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def wikilink_extractor(content: str, path: str) -> list[Ref]:
    """提取 wiki 链接及内联 Markdown 本地链接；不是完整 CommonMark 解析器。

    忽略代码围栏、缩进代码、行内代码、HTML 注释和转义的起始括号。
    引用式链接、HTML 链接暂不支持。返回原始引用，不根据 path 解析目标。
    """

    text = _mask_code(content)
    out = []
    token = re.compile(r"!?\[\[([^\[\]\n]+)\]\]|(!?)\[[^\[\]\n]*\]\(")
    end = 0
    for m in token.finditer(text):
        if m.start() < end or _escaped(text, m.start()):
            continue
        if m.group(1) is not None:
            # 表格内用 \| 分隔别名，避免与表格列分隔符冲突。
            target = re.split(r"\\?\|", m.group(1), maxsplit=1)[0].strip()
            embed = m.group(0).startswith("!")
        else:
            parsed = _markdown_destination(text, m.end())
            if parsed is None:
                continue
            target, end = parsed
            # 外部 URL（包括 mailto/data 等 scheme）不进入本地知识图谱。
            if re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:", target) or target.startswith("//"):
                continue
            target = unquote(target)
            embed = bool(m.group(2))
        if target:
            out.append(Ref(target, "embed" if embed else "link"))
    return out


def _escaped(text: str, at: int) -> bool:
    start = at
    while start > 0 and text[start - 1] == "\\":
        start -= 1
    return (at - start) % 2 == 1


def _columns(text: str) -> int:
    """按 4 列制表位计算宽度。"""

    col = 0
    for c in text:
        col += 4 - col % 4 if c == "\t" else 1
    return col


def _item_column(m: re.Match) -> int:
    """列表项正文所在列；标记后超过 4 列空白时按 CommonMark 只算 1 列。"""

    marker, gap = _columns(m[1]), _columns(m[1] + m[2])
    return gap if m[2] and gap - marker <= 4 else marker + 1


def _mask_code(content: str) -> str:
    """保留字符偏移，屏蔽不应产生引用的代码和注释。

    缩进代码不能打断段落；列表内需比列表项正文再缩进 4 列才算代码，
    因此嵌套列表与段落续行里的链接仍会提取。
    """

    lines = []
    fence = None
    in_code = paragraph = False
    blank_before = True
    list_col: Optional[int] = None
    for line in re.findall(r"[^\n]*\n|[^\n]+", content):
        body = line.rstrip("\r\n")
        blank = not body.strip()
        indent = _columns(body[: len(body) - len(body.lstrip(" \t"))])
        code_indent = 4 + (list_col or 0)
        marker = _FENCE.match(body)
        if marker and indent > 3 and list_col is None:
            marker = None
        hidden = True
        if fence is not None:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= fence[1] and not marker[2].strip():
                fence = None
        elif marker and not (marker[1][0] == "`" and "`" in marker[2]):
            fence = (marker[1][0], len(marker[1]))
            in_code = False
        elif (in_code and (blank or indent >= code_indent)) or (
            not blank and not paragraph and indent >= code_indent
        ):
            in_code = True
        else:
            hidden = in_code = False
            item = _LIST_ITEM.match(body)
            if item:
                list_col = _item_column(item)
            elif _HEADING.match(body) or (blank_before and not blank and indent == 0):
                list_col = None
        paragraph = not hidden and not blank and not _HEADING.match(body)
        blank_before = blank
        lines.append(re.sub(r"[^\r\n]", " ", line) if hidden else line)
    text = "".join(lines)

    # 行内代码与 HTML 注释按出现先后处理，先出现者生效。
    chars = list(text)
    i = 0
    while i < len(text):
        if text[i] == "`" and not _escaped(text, i):
            run = _BACKTICKS.match(text, i)[0]
            # 行内代码不跨段落；未闭合的反引号是普通文本。
            para = _BLANK_LINE.search(text, i)
            closing = re.compile(r"(?<!`)" + run + r"(?!`)").search(
                text, i + len(run), para.start() if para else len(text)
            )
            if closing is None:
                i += len(run)
                continue
            end = closing.end()
        elif text.startswith("<!--", i) and not _escaped(text, i):
            close = text.find("-->", i + 4)
            if close >= 0:
                end = close + 3
            elif _block_start(text, i):
                end = len(text)  # 行首的注释块未闭合时延续到文末
            else:
                i += 4
                continue
        else:
            i += 1
            continue
        for k in range(i, end):
            if chars[k] not in "\r\n":
                chars[k] = " "
        i = end
    return "".join(chars)


def _block_start(text: str, at: int) -> bool:
    start = text.rfind("\n", 0, at) + 1
    return at - start <= 3 and not text[start:at].strip(" ")


def _markdown_destination(text: str, start: int) -> Optional[tuple[str, int]]:
    """支持括号嵌套、反斜线转义、<含空格路径> 和可选链接标题。"""

    i = start
    while i < len(text) and text[i].isspace():
        i += 1
    angle = i < len(text) and text[i] == "<"
    if angle:
        i += 1
    dest, depth = [], 0
    while i < len(text):
        c = text[i]
        if c == "\\" and i + 1 < len(text) and text[i + 1] in r"\()<> ":
            dest.append(text[i + 1])
            i += 2
            continue
        if angle:
            if c == ">":
                i += 1
                break
            if c in "\r\n":
                return None
        else:
            if c == "(":
                depth += 1
            elif c == ")":
                if depth == 0:
                    return "".join(dest), i + 1
                depth -= 1
            elif c.isspace() and depth == 0:
                break
        dest.append(c)
        i += 1
    else:
        return None
    # 标题仅接受一对引号或括号；不能把不完整语法当作引用。
    tail = re.match(r'''\s*(?:(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\((?:\\.|[^)\\])*\))\s*)?\)''', text[i:])
    return ("".join(dest), i + tail.end()) if tail else None


def _strip_subpath(link: str) -> str:
    """ET()：剥 ``#heading`` / ``#^block`` 子路径。"""

    return link.split("#", 1)[0]


def _strip_ext(name: str, ext: str) -> str:
    """BL()：剥默认扩展名（Obsidian 语义：.md 可省，其他扩展名必须写全）。"""

    if name.lower().endswith(ext.lower()):
        return name[: -len(ext)]
    return name


def _basename(path: str) -> str:
    """nu()：取路径最后一段（含扩展名）。uniqueFileLookup 以此为键。"""

    return path.rsplit("/", 1)[-1]


def _name_key(path: str) -> str:
    # 与 resolve() 查询时取 basename 的方式一致；PurePosixPath 在大库重建时是主要开销。
    return _basename(path.lower())


def _folder(path: str) -> str:
    return path.rsplit("/", 1)[0].lower() if "/" in path else ""


def _rank(path: str) -> tuple[int, str]:
    # 等长候选按路径排序，结果不依赖 SQLite 的返回顺序。
    return len(path), path


def _lookup_keys(link: str, ext: str) -> set[str]:
    """resolve() 第一级可能查询的文件名键；只有这些文件名的增删会改变该引用的解析。"""

    raw = _strip_subpath(link).strip()
    if not raw:
        return set()
    keys = {_basename((raw + ext).lower())}
    key = _basename(raw.lower())
    if "." in key:
        keys.add(key)
    return keys


class LinkEngine:
    def __init__(
        self,
        db: str = ":memory:",
        *,
        extractor: Optional[Extractor] = None,
        default_ext: str = DEFAULT_EXT,
        extractor_key: Optional[str] = None,
        timeout: float = 20.0,
    ) -> None:
        self.cx = sqlite3.connect(db, timeout=timeout)
        self.cx.execute("PRAGMA journal_mode=WAL")
        self.extractor: Extractor = extractor or wikilink_extractor
        # 自定义提取器须返回与路径无关的原始引用。持久化复用时显式传版本键；
        # 未传则每个实例独立命名空间，避免误复用另一实现的结果。
        self.extractor_key = extractor_key or (
            f"custom-{uuid.uuid4().hex}" if extractor else EXTRACTOR_KEY
        )
        self.ext = default_ext
        self._schema()

    @contextmanager
    def _write(self) -> Iterator[None]:
        """写事务开始即取写锁，事务内的判断与写入看到同一份状态。"""

        self.cx.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.cx.rollback()
            raise
        self.cx.commit()

    def _schema(self) -> None:
        self.cx.executescript(
            """
            CREATE TABLE IF NOT EXISTS material_fingerprint(
                path TEXT PRIMARY KEY,
                mtime REAL NOT NULL,
                size INTEGER NOT NULL,
                content_sha TEXT NOT NULL,
                extractor_key TEXT NOT NULL DEFAULT 'wikilinks-v1'
            );
            CREATE TABLE IF NOT EXISTS parsed_cache(
                extractor_key TEXT NOT NULL,
                content_sha TEXT NOT NULL,
                refs_json TEXT NOT NULL,
                PRIMARY KEY(extractor_key, content_sha)
            );
            CREATE TABLE IF NOT EXISTS forward_refs(
                doc TEXT NOT NULL,
                target TEXT NOT NULL,
                count INTEGER NOT NULL,
                PRIMARY KEY(doc, target)
            );
            CREATE TABLE IF NOT EXISTS unresolved_refs(
                doc TEXT NOT NULL,
                unit_text TEXT NOT NULL,
                count INTEGER NOT NULL,
                PRIMARY KEY(doc, unit_text)
            );
            """
        )
        # 已是当前 schema 时只做只读检查，不占写锁；需要升级时才加锁并在锁内复查。
        if self._outdated():
            with self._write():
                self._migrate()

    def _outdated(self) -> bool:
        columns = {r[1] for r in self.cx.execute("PRAGMA table_info(material_fingerprint)")}
        names = {r[0] for r in self.cx.execute("SELECT name FROM sqlite_master")}
        return (
            "extractor_key" not in columns
            or self._cache_primary_key() != ["extractor_key", "content_sha"]
            or not {"ref_keys", "ref_keys_key", "forward_refs_target"} <= names
        )

    def _cache_primary_key(self) -> list[str]:
        rows = [r for r in self.cx.execute("PRAGMA table_info(parsed_cache)") if r[5]]
        return [r[1] for r in sorted(rows, key=lambda r: r[5])]

    def _migrate(self) -> None:
        # 升级早期 schema；旧缓存保留，但新版提取器不会命中它。
        columns = {r[1] for r in self.cx.execute("PRAGMA table_info(material_fingerprint)")}
        if "extractor_key" not in columns:
            self.cx.execute(
                "ALTER TABLE material_fingerprint ADD COLUMN extractor_key TEXT NOT NULL"
                " DEFAULT 'wikilinks-v1'"
            )
        columns = {r[1] for r in self.cx.execute("PRAGMA table_info(parsed_cache)")}
        # 新旧 schema 都统一为 (提取器版本, 内容 hash) 复合主键。
        if self._cache_primary_key() != ["extractor_key", "content_sha"]:
            self.cx.execute("ALTER TABLE parsed_cache RENAME TO parsed_cache_legacy")
            self.cx.execute(
                "CREATE TABLE parsed_cache(extractor_key TEXT NOT NULL, content_sha TEXT NOT NULL,"
                " refs_json TEXT NOT NULL, PRIMARY KEY(extractor_key, content_sha))"
            )
            key = "extractor_key" if "extractor_key" in columns else "'wikilinks-v1'"
            self.cx.execute(
                f"INSERT INTO parsed_cache SELECT {key}, content_sha, refs_json FROM parsed_cache_legacy"
            )
            self.cx.execute("DROP TABLE parsed_cache_legacy")
        if self.cx.execute("SELECT 1 FROM sqlite_master WHERE name='ref_keys'").fetchone() is None:
            self.cx.execute(
                "CREATE TABLE ref_keys(doc TEXT NOT NULL, key TEXT NOT NULL, PRIMARY KEY(doc, key))"
            )
            # 早期库没有该表：按已缓存的引用回填，缺缓存的文档须重新 touch。
            for path, sha, extractor_key in self.cx.execute(
                "SELECT path, content_sha, extractor_key FROM material_fingerprint"
            ).fetchall():
                keys = set()
                for ref in self._cached_refs(sha, extractor_key) or ():
                    keys |= _lookup_keys(ref.text, self.ext)
                self.cx.executemany(
                    "INSERT INTO ref_keys(doc, key) VALUES(?,?)", [(path, k) for k in keys]
                )
        self.cx.execute("CREATE INDEX IF NOT EXISTS ref_keys_key ON ref_keys(key)")
        self.cx.execute("CREATE INDEX IF NOT EXISTS forward_refs_target ON forward_refs(target)")

    # ------------------------------------------------------------------ 索引

    def _paths(self) -> list[str]:
        return [r[0] for r in self.cx.execute("SELECT path FROM material_fingerprint ORDER BY path")]

    def _name_index(self) -> dict[str, list[str]]:
        """uniqueFileLookup：文件名(含扩展名,小写) → 路径列表。

        每轮解析或变更传播构建一次。
        大规模接入时应换成增量维护或物化表。
        """

        idx: dict[str, list[str]] = {}
        for path in self._paths():
            idx.setdefault(_name_key(path), []).append(path)
        return idx

    # ------------------------------------------------------------- 四级解析

    def resolve(self, linkpath: str, source: Optional[str] = None) -> list[str]:
        """getLinkpathDest() 的移植。返回按优先级排序的候选路径；空列表=未解析。"""

        return self._resolve(linkpath, source, self._name_index())

    def _resolve(self, linkpath: str, source: Optional[str], idx: dict[str, list[str]]) -> list[str]:
        raw = _strip_subpath(linkpath).strip()
        if not raw:
            return [source] if source is not None and self._has_path(source) else []

        # 一级：basename 直接查；无扩展名则补默认扩展名
        n = raw.lower()
        key = _basename(n)
        cands = idx.get(key) if "." in key else None
        if not cands:
            n = (raw + self.ext).lower()
            key = _basename(n)
            cands = idx.get(key)
        if not cands:
            return []

        # basename 恰为完整链接文本（无目录部分）且唯一 → 直达
        if key == n and len(cands) == 1:
            return list(cands)

        folder = _folder(source) if source else ""

        # 二级：./ ../ 相对路径，基于源目录归一；未命中继续落后续层级
        if n.startswith("./") or n.startswith("../"):
            if n.startswith("./../"):
                n = n[2:]
            if n.startswith("./"):
                n = f"{folder}/{n[2:]}" if folder else n[2:]
            else:
                base = folder
                while n.startswith("../"):
                    n = n[3:]
                    base = _folder(base) if "/" in base else ""
                n = f"{base}/{n}" if base else n

        # 三级：剥前导 / 后全路径匹配；显式绝对前缀未命中时停止
        absolute = raw.startswith("/")
        if n.startswith("/"):
            n = n[1:]
        for p in cands:
            if p.lower() == n:
                return [p]
        if absolute:
            return []

        # 四级：按路径段对齐的后缀匹配，源同目录优先，组内路径短者优先。
        # sub/目标 不匹配 xsub/目标.md：知识图谱里连错比未解析更难发现。
        same, other = [], []
        for p in cands:
            lp = p.lower()
            if lp.endswith("/" + n):
                (same if folder and lp.startswith(folder + "/") else other).append(p)
        same.sort(key=_rank)
        other.sort(key=_rank)
        return same + other

    def _has_path(self, path: str) -> bool:
        return self.cx.execute(
            "SELECT 1 FROM material_fingerprint WHERE path=?", (path,)
        ).fetchone() is not None

    # --------------------------------------------------------- 增量维护

    def touch(
        self,
        path: str,
        mtime: float,
        size: int,
        content: Optional[str] = None,
        sha: Optional[str] = None,
    ) -> str:
        """computeFileMetadataAsync() 的移植。返回 'parsed' / 'reused'。

        优先复用 (extractor_key, content_sha) 缓存。仅在没有提供内容/hash 时
        信任 mtime+size 短路；提供内容时始终核验 hash，防同时间戳覆盖。
        缓存命中仍重算目标：解析结果还取决于库里其他文档的增删。
        提取在写事务之外进行；是否为新文档在写事务内判断，提取期间的并发增删不会漏传播。
        """

        old = self.cx.execute(
            "SELECT mtime, size, content_sha, extractor_key FROM material_fingerprint WHERE path=?",
            (path,),
        ).fetchone()
        if (
            old
            and old[0] == mtime
            and old[1] == size
            and old[3] == self.extractor_key
            and content is None and sha is None
            and self._cached_refs(old[2], old[3]) is not None
        ):
            with self._write():
                self._resolve_refs(path)
            return "reused"

        if content is not None:
            actual_sha = content_sha(content)
            if sha is not None and sha != actual_sha:
                raise ValueError("sha 与 content 不一致")
            sha = actual_sha
        if sha is None:
            raise ValueError("touch 需要提供 content 或 sha")
        refs = self._cached_refs(sha, self.extractor_key)
        reused = refs is not None
        if refs is None:
            if content is None:
                raise ValueError("内容未提供且该 sha 无缓存")
            refs = self.extractor(content, path)

        with self._write():
            is_new = not self._has_path(path)
            self.cx.execute(
                "INSERT OR REPLACE INTO material_fingerprint(path, mtime, size, content_sha, extractor_key)"
                " VALUES(?,?,?,?,?)",
                (path, mtime, size, sha, self.extractor_key),
            )
            self.cx.execute(
                "INSERT OR REPLACE INTO parsed_cache(extractor_key, content_sha, refs_json) VALUES(?,?,?)",
                (self.extractor_key, sha, json.dumps([(r.text, r.kind) for r in refs], ensure_ascii=False)),
            )
            idx = self._name_index()
            self._resolve_refs(path, idx)
            if is_new:
                self._update_related([path], idx)
        return "reused" if reused else "parsed"

    def _cached_refs(self, sha: str, extractor_key: str) -> Optional[list[Ref]]:
        row = self.cx.execute(
            "SELECT refs_json FROM parsed_cache WHERE content_sha=? AND extractor_key=?", (sha, extractor_key)
        ).fetchone()
        if row is None:
            return None
        return [Ref(text, kind) for text, kind in json.loads(row[0])]

    def _resolve_refs(self, doc: str, idx: Optional[dict[str, list[str]]] = None) -> None:
        """遍历该文档引用，填正向/未解析计数表及查询过的文件名。"""

        row = self.cx.execute(
            "SELECT content_sha, extractor_key FROM material_fingerprint WHERE path=?", (doc,)
        ).fetchone()
        if row is None:
            return
        refs = self._cached_refs(row[0], row[1])
        if refs is None:
            raise ValueError(f"文档缺少解析缓存，需要重新 touch: {doc}")
        if idx is None:
            idx = self._name_index()
        forward: dict[str, int] = {}
        unresolved: dict[str, int] = {}
        keys: set[str] = set()
        for ref in refs:
            keys |= _lookup_keys(ref.text, self.ext)
            cands = self._resolve(ref.text, doc, idx)
            if cands:
                forward[cands[0]] = forward.get(cands[0], 0) + 1
            else:
                key = _strip_ext(_strip_subpath(ref.text).strip(), self.ext)
                unresolved[key] = unresolved.get(key, 0) + 1
        for table in ("forward_refs", "unresolved_refs", "ref_keys"):
            self.cx.execute(f"DELETE FROM {table} WHERE doc=?", (doc,))
        self.cx.executemany(
            "INSERT OR REPLACE INTO forward_refs(doc, target, count) VALUES(?,?,?)",
            [(doc, t, c) for t, c in forward.items()],
        )
        self.cx.executemany(
            "INSERT OR REPLACE INTO unresolved_refs(doc, unit_text, count) VALUES(?,?,?)",
            [(doc, t, c) for t, c in unresolved.items()],
        )
        self.cx.executemany(
            "INSERT INTO ref_keys(doc, key) VALUES(?,?)", [(doc, k) for k in keys]
        )

    def rename(self, old: str, new: str) -> None:
        """搬缓存键，新旧名都交给变更传播。新路径已存在时报错。"""

        if old == new:
            return
        with self._write():
            if not self._has_path(old):
                return
            if self._has_path(new):
                raise ValueError(f"目标路径已存在: {new}")
            self.cx.execute(
                "UPDATE material_fingerprint SET path=? WHERE path=?", (new, old)
            )
            for table in ("forward_refs", "unresolved_refs", "ref_keys"):
                self.cx.execute(f"UPDATE {table} SET doc=? WHERE doc=?", (new, old))
            # 源目录变化会改变 ./ 和 ../ 的含义，即使没有任何其他文件引用它。
            idx = self._name_index()
            self._resolve_refs(new, idx)
            self._update_related([old, new], idx)

    def delete(self, path: str) -> None:
        """清该文档的记录，触发变更传播。"""

        with self._write():
            self.cx.execute("DELETE FROM material_fingerprint WHERE path=?", (path,))
            for table in ("forward_refs", "unresolved_refs", "ref_keys"):
                self.cx.execute(f"DELETE FROM {table} WHERE doc=?", (path,))
            self._update_related([path])

    def update_related(self, changed: Iterable[str]) -> None:
        """只重算引用了变更目标的文档。

        按 ref_keys 定位解析时查询过变更路径文件名的文档；同名候选变化也会影响
        解析优先级，这些文档全部重算。
        """

        with self._write():
            self._update_related(changed)

    def _update_related(
        self, changed: Iterable[str], idx: Optional[dict[str, list[str]]] = None
    ) -> None:
        keys = sorted({_name_key(p) for p in changed})
        if not keys:
            return
        docs = [
            r[0]
            for r in self.cx.execute(
                f"SELECT DISTINCT doc FROM ref_keys WHERE key IN ({','.join('?' * len(keys))}) ORDER BY doc",
                keys,
            ).fetchall()
        ]
        if idx is None:
            idx = self._name_index()
        for doc in docs:
            self._resolve_refs(doc, idx)

    def prune_cache(self) -> int:
        """删除已无文档使用的解析缓存，返回删除行数。

        内容回退到被删除的旧版本时需要重新抽取；适合在批量重建或升级提取器后调用。
        """

        with self._write():
            return self.cx.execute(
                "DELETE FROM parsed_cache WHERE NOT EXISTS (SELECT 1 FROM material_fingerprint f"
                " WHERE f.content_sha = parsed_cache.content_sha AND f.extractor_key = parsed_cache.extractor_key)"
            ).rowcount

    # ------------------------------------------------------------- 查询面

    def backlinks(self, target: str) -> list[tuple[str, int]]:
        """反链 = 正向表即时求逆。"""

        rows = self.cx.execute(
            "SELECT doc, count FROM forward_refs WHERE target=? ORDER BY count DESC, doc",
            (target,),
        ).fetchall()
        return [(r[0], r[1]) for r in rows]

    def unresolved_all(self) -> list[dict]:
        """全库未解析引用聚合。"""

        agg: dict[str, dict] = {}
        for doc, text, count in self.cx.execute(
            "SELECT doc, unit_text, count FROM unresolved_refs ORDER BY unit_text, doc"
        ):
            slot = agg.setdefault(text, {"link": text, "sources": [], "count": 0})
            slot["sources"].append(doc)
            slot["count"] += count
        return sorted(agg.values(), key=lambda x: x["link"])

    def orphans(self) -> list[str]:
        """无入链文档。"""

        linked = {
            r[0]
            for r in self.cx.execute("SELECT DISTINCT target FROM forward_refs")
        }
        return sorted(p for p in self._paths() if p not in linked)

    def deadends(self) -> list[str]:
        """无出链文档。"""

        outgoing = {r[0] for r in self.cx.execute("SELECT DISTINCT doc FROM forward_refs")}
        return sorted(p for p in self._paths() if p not in outgoing)

    def suggestions(self) -> list[dict]:
        """补全候选包含已知文档和未解析键。"""

        known = [_strip_ext(PurePosixPath(p).name, self.ext) for p in self._paths()]
        known_set = {k.lower() for k in known}
        return [
            u
            for u in self.unresolved_all()
            if u["link"].lower() not in known_set
        ]

    def close(self) -> None:
        self.cx.close()
