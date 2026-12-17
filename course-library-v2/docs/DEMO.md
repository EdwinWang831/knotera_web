# 五页样书演示

[在线演示](https://demo.knotera.cn/)从一份带批注的样书开始。打开一个疑问，选择「还没懂」，再追问同一段内容。回答下方会标明参考了哪些学习记录。不同访客各自保存状态。

## 本地体验

先按[应用说明](../README.md)安装依赖。在 `course-library-v2` 目录启动模拟服务，无需模型密钥。

```sh
workdir="$(mktemp -d)" && \
  .venv/bin/python tools/demo_server.py --data "$workdir/sample" --port 8796
```

打开 [127.0.0.1:8796](http://127.0.0.1:8796/)。**启动脚本会清空并重建 `--data` 指向的目录**。请保留命令里的临时路径。默认回答来自模拟服务，可用来检查引导、批注和历史记录。显式使用 `--real` 会调用已配置的模型，可能产生费用。

## 阅读状态和引文

[初始化脚本](../tools/demo_seed.py)把五张页面图和[逐行文本](../demo/book-text.json)合成带文字层的 PDF。框选、选字和引用定位都使用这层文字。初始的标记和提问来自[示例数据](../demo/xiaolin.json)。

[演示服务](../classroom/demo.py)将读者状态与访客编号关联，并限制可以访问的资料和操作。样书不提供个人书库的导入、搜索和手写功能。完整书架示例见[快速开始](../../README.md#在本机试一遍)。

安装 Playwright 及其 Chromium 和 WebKit 浏览器后，可在演示服务运行时执行 `node tools/knotera/judge-check.cjs`，检查桌面和移动端的引导流程。
