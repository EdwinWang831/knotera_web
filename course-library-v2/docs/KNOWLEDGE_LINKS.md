# 知识联结：引用与索引基础层

`classroom/link_engine.py` 提供确定性的文件级引用解析、正向引用计数、反链查询、
未解析引用和增量更新。通过 `Store.link_index()` 使用当前用户数据目录内的
`knowledge-links.sqlite3`；按需创建，不修改 `classroom.sqlite3` 的业务表。

链接解析与反链查询的设计参考了 Obsidian。实现见 [link_engine.py](../classroom/link_engine.py)。

## 使用

```python
# store 必须是当前账户已有的 Store；不从客户端接收数据库路径。
with store.link_index() as links:
    links.touch('数学/笔记.md', mtime=1, size=6, content='[[测度]]')
    links.touch('数学/测度.md', mtime=2, size=3, content='定义。')
    assert links.backlinks('数学/测度.md') == [('数学/笔记.md', 1)]
    candidates = links.resolve('测度', '数学/笔记.md')
```

路径是调用方提供的逻辑名称，不读取或写入同名文件。索引命名空间属于单个用户；
现有账户运行时各自的 `CLASSROOM_DATA_DIR` 自然分隔数据库。每次 context 独立打开
并关闭连接；一条 touch/rename/delete 及其触发的关系更新原子提交，整个 context
不是跨多次方法调用的大事务。写操作开始即取写锁（`BEGIN IMMEDIATE`），提取在锁外
进行；打开已是当前 schema 的索引只做只读检查，不等待其他写入者。

touch 不能区分"删除之后才完成的重抽取"和"删除后重新加入"：提取期间该文档被删除，
touch 仍会写回它。接入层须按材料串行处理生命周期事件，或在写回前确认材料仍存在。

## 已提供的保证与行为

- 只保存一份正向关系，反链按 target 查询。`forward_refs(target)` 有 SQLite 索引。
- `resolve` 返回有序路径候选。规则借鉴 Obsidian：无目录的唯一文件名、相对路径、
  全路径、后缀/同目录/短路径优先；等长候选按路径排序。后缀按路径段对齐，
  `sub/目标` 不匹配 `xsub/目标.md`。文件级引用计数取首个候选；语义知识点接入时，
  调用方必须检查歧义，不把同名候选自动视为同一个概念。
- 新建目标后，先前未解析的 basename、目录及后缀引用自动重算；新建同名文件也
  重算可能改变优先级的引用。删除与改名触发相同的变更传播。`ref_keys` 记录每篇
  文档解析时查询过的文件名，变更只重算查询过该文件名的文档。改名到已存在的路径
  会报错且不做任何修改。
- 移动源文件会重算自身的相对链接和自身标题引用。`rename` 不改写原内容中的链接
  文本；保持原目标的改名流程须由调用方先改写引用，再用新内容 touch。
- 缓存键为 `(extractor_key, content_sha)`，保存的是未解析引用，因此相同内容能在
  不同目录复用抽取结果，同时分别解析目标。提供 content 时核验 hash，提供的 sha
  不一致则报错；仅不提供 content/sha 时才信任 mtime+size 的快捷判断。
- 表为 material_fingerprint、parsed_cache、forward_refs、unresolved_refs 及 ref_keys。
  可升级早期 schema（按已缓存的引用回填 ref_keys）；旧缓存保留，更新提取器版本后
  须用原内容逐文档 touch。`prune_cache()` 删除已无文档使用的缓存版本。
- 默认提取器支持 `[[目标|别名]]`、`![[附件]]`、内联 Markdown 本地链接及图片；
  表格内可用 `[[目标\|别名]]`。排除代码围栏、缩进代码、行内代码、HTML 注释与
  转义括号，并忽略外部 URL。缩进代码不能打断段落；列表内需比列表项正文再缩进
  4 列才算代码，因此嵌套列表和段落续行里的链接照常提取。行内代码不跨段落，与
  HTML 注释按出现先后生效；行内未闭合的 `<!--` 是普通文本，行首未闭合的注释块
  延续到文末。它只覆盖有界语法子集，不完整支持 CommonMark、引用式/HTML 链接以及
  引用块内的代码块。标题/块后缀目前只用于确定文件归属。

自定义提取器通过 `store.link_index(extractor=..., extractor_key='name-v1')` 注入。
必须返回与源路径无关的原始 `Ref`，不在提取阶段将相对路径解析为绝对目标。
模型、提示词或配置变化时换 extractor_key。`Store.link_index` 要求自定义提取器
带 extractor_key：否则每次打开都会换缓存空间，持久库会重复抽取每篇文档且缓存
无限增长。直接构造 `LinkEngine` 时未指定版本键，则每个实例使用独立缓存空间，
仅适合 `:memory:` 临时索引。

## 与材料及语义层的接入边界

这一版提供可调用的后端基础模块，不自动索引现有 PDF/OCR、改写材料、调用模型或
提供新的 HTTP/UI 入口。由后续接入层监听新增、重抽取、删除、回收站和恢复事件，
以当前账户的 Store 打开索引并维护其生命周期；备份该派生库，或从原内容重建它。

接入知识点时还需稳定的 document/unit ID、章节范围、来源页码/文本证据位置、
关系类型、歧义确认和撤回记录。当前 Ref/计数表没有保存证据位置；未解析引用只代表
目标没找到，可能来自缺材料、别名或 OCR 错误，不能直接判为用户的知识缺口。
未链接提及、概念同义归并和定理依赖判断属于后续功能。

接线时注意：`delete_material` 目前不清理该索引；书本问答的回答用 `[[n]]` 表示
第 n 条引文（见 BOOK_QA.md），不能直接交给默认提取器。

每次写入构建一次名称索引，变更传播经 `ref_keys` 索引只定位受影响的文档。
本机逐篇 touch 建库（每篇 5 条链接）：1000 篇约 1.3 秒，5000 篇约 23 秒，耗时
仍随文档数平方增长，主要来自每次写入重建名称索引；大批量导入需要增量维护的名称表。
真实大库与并发性能仍需单独验证。

## 验证

在 `course-library-v2` 下运行：

```sh
python -m pytest tests/test_link_engine.py tests/test_link_index_store.py -q
python tools/check_reading.py
```

前者包含引擎回归及 Store 的懒创建、持久化、连接关闭、两个账户隔离测试。
引擎用固定种子执行 100 步增删、改名与移动，逐步比较增量结果与所有目标就绪后的
全量重建；还覆盖抽取调用次数、同名优先级、事务回滚、数据库重开及旧 schema 迁移。
`check_reading.py` 已纳入这些用例，现有 PR CI 会运行。
