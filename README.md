<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="course-library-v2/assets/knotera/brand/lockup-dark.svg">
    <img src="course-library-v2/assets/knotera/brand/lockup.svg" alt="Knotera · Web &amp; API" width="214">
  </picture>
</p>

<p align="center"><strong>把没想通的那一步留在书页旁。</strong></p>

<p align="center">
  <a href="https://demo.knotera.cn/">免登录体验</a> · <a href="https://knotera.cn/">官网</a> · <a href="LICENSE">许可证</a> · <a href="README.en.md">English</a>
</p>

<p align="center">
  <img src="docs/images/reading.svg" width="100%" alt="阅读示意图，比较 x 的十二次方在两个区间上的上确界。">
</p>

**Knotera 是一个双页 AI 阅读器。** 左页是教材，右页放批注、追问和交互式图表。这个仓库包含 Web 阅读器、FastAPI 后端和演示站。

## 换个区间，答案会变吗？

在 `[0, 1)` 上，每个固定的 x 都满足 xⁿ → 0。**为什么整条曲线却进不了误差带？** 试着增大 n，观察右端那一小截红线。再把区间换成 `[0, 0.8]`，看看它去了哪里。

<p align="center">
  <img width="49%" src="docs/images/interval-open.png" alt="交互样例截图，半开区间上仍有一段红色曲线在误差带外。">
  <img width="49%" src="docs/images/interval-closed.png" alt="交互样例截图，右端点改为 0.8 后整条曲线进入误差带。">
</p>

两张图来自同一个[交互样例](course-library-v2/assets/knotera/viz/samples.js)，都取 n = 12、ε = 0.2。左图的误差上确界是 1。右图中它只有约 0.069，整条曲线都落进了误差带。

## 从一句追问到一页笔记

- **这句话在书里吗？** 系统从同一版本的当前页和邻页取材，再通过关键词和可选的向量检索补充段落。只有来源编号和连续引文都能匹配，引用才会带上版本、页码和选区。推理是否成立仍需读者判断。
- **上次没懂，这次怎么讲？** 在[免登录演示](https://demo.knotera.cn/)里选「带我走一遍」，点一次「还没懂」，看看下一次解释参考了哪些记录。标成「弄懂了」后，这个疑问就会从待解决列表里移走。学习记录不能充当教材引文。
- **哪里还讲过这个概念？** 在完整书库的批注里写下 `[[一致收敛]]`，就能把这页系到同名的「结」上，和其他资料里的定义、反例、习题一起看。概念改名后，旧名仍能找到它。

## 在本机试一遍

需要 Python 3.11 或 3.12。以下命令从仓库根目录开始，适用于 macOS 和 Linux，默认使用模拟模型，无需密钥。

```sh
cd course-library-v2
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
workdir="$(mktemp -d)" && \
  .venv/bin/python tools/local_server.py \
    --data "$workdir/library" --port 8797 --knots
```

1. 打开[交互图示例](http://127.0.0.1:8797/course-library-v2/assets/knotera/viz/gallery.html#uniform-convergence)，把第二张图的 n 调到 12，再切换区间。
2. 打开[书架](http://127.0.0.1:8797/course-library-v2/knotera.html#home)，进入「数学分析 → 结 → 一致收敛」。同一服务也能连接 iPad 模拟器。

> **只用临时目录。** 两个示例脚本启动时都会先删除再重建 `--data` 目录。请保留 `mktemp`，避免误删自己的资料。书库示例还会占用相邻的 8798 端口。

<details>
<summary>单独运行带引导的五页样书</summary>

在 `course-library-v2` 目录中运行以下命令，打开 [127.0.0.1:8796](http://127.0.0.1:8796/)。这里可以试追问和学习记录。上面的交互图与「结」使用另一个示例服务。

```sh
workdir="$(mktemp -d)" && \
  .venv/bin/python tools/demo_server.py \
    --data "$workdir/sample" --port 8796
```

</details>

## 从一次提问读源码

| 想弄清的问题 | 从这里读起 |
| --- | --- |
| 同一本书里，怎样检索和核对引文？ | [取材与引文](course-library-v2/classroom/book_qa.py) · [语义检索](course-library-v2/classroom/semantic.py) · [问答协议](course-library-v2/docs/BOOK_QA.md) |
| 追问会带入哪些上下文，谁来回答？ | [会话](course-library-v2/classroom/memory.py) · [模型路由](course-library-v2/classroom/routing.py) · [访客隔离](course-library-v2/classroom/demo.py) |
| 模型生成的图怎么运行？ | [生成图示](course-library-v2/classroom/visualize.py) · [沙盒 iframe](course-library-v2/assets/knotera/viz/host.js) · [绘图接口](course-library-v2/assets/knotera/viz/REFERENCE.md) |
| 不同资料怎样按概念关联？ | [结](course-library-v2/classroom/knots.py) · [链接索引](course-library-v2/classroom/link_engine.py) · [回归测试](course-library-v2/tests/test_knots.py) |

### 运行阅读回归

在 `course-library-v2` 目录执行，需要 Node.js 22 和前面创建的 Python 环境。[CI](.github/workflows/reading-regression.yml) 使用同一入口。

```sh
.venv/bin/python -m pip install pytest
.venv/bin/python tools/check_reading.py
```

<details>
<summary>阅读器、站点与部署文档</summary>

- [应用总览](course-library-v2/README.md) · [阅读器](course-library-v2/docs/KNOTERA.md) · [文档处理](course-library-v2/docs/DOCUMENT_PROCESSING.md) · [站点](site/README.md)
- [配置模板](.env.example) · [部署](course-library-v2/deploy/README.md) · [账号](course-library-v2/docs/EMAIL_ACCOUNTS.md) · [演示环境](course-library-v2/docs/DEMO.md)
- 网址、部署路径和 CI 沿用 `course-library-v2` 这个目录名。运行日志和本地配置留在仓库外。

</details>

## 许可与依赖

Knotera 自有代码采用 [Apache 2.0](LICENSE)。内置组件、演示素材和 PyMuPDF 的许可范围见[第三方说明](THIRD_PARTY_NOTICES.md)。
