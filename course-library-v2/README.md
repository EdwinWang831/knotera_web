# Knotera 阅读器与后端

[快速开始](../README.md#在本机试一遍)提供两个无需密钥的示例。书架示例用于体验跨资料的概念联系，五页样书用于体验追问和学习记录。两者均在启动时重建数据目录，**请只用新建的临时目录**。

## 使用自己的资料

在本目录下用 Python 3.11 或 3.12 创建虚拟环境。下列命令让应用仅在本机回环地址监听。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn classroom.api:app --host 127.0.0.1 --port 8766
```

打开[书架](http://127.0.0.1:8766/course-library-v2/)，导入有权使用的资料。默认数据目录为 `.classroom-data/`。如需更换位置，请在启动前设置 `CLASSROOM_DATA_DIR`。不要把它传给示例脚本。

文档识别、问答和课堂录音可以连接外部服务。请先检查[配置模板](../.env.example)和各服务的数据处理范围。使用真实服务可能产生费用。课堂音频转码另外需要 `ffmpeg` 和 `ffprobe`。

## 按功能阅读代码

| 功能 | 入口 |
| --- | --- |
| 阅读、批注和手写 | [阅读器](docs/KNOTERA.md) · [笔迹几何](assets/knotera/INK_SOURCES.md) |
| 资料关联 | [结](docs/KNOTS.md) · [引用索引](docs/KNOWLEDGE_LINKS.md) |
| PDF 导入、识别与重排 | [处理流程](docs/DOCUMENT_PROCESSING.md) · [重排实现](classroom/typesetting.py) |
| 提问、追问和引文核对 | [问答协议](docs/BOOK_QA.md) · [交互图接口](assets/knotera/viz/REFERENCE.md) |
| 账号与服务 | [账号隔离](docs/EMAIL_ACCOUNTS.md) · [部署说明](deploy/README.md) |

## 本地验证

在本目录中执行，需要 Node.js 22。测试使用临时数据和模拟服务。

```sh
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python tools/check_reading.py
.venv/bin/python -m pytest -q
```
